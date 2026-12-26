from datetime import date

import pytest

from budgetapp import ahead, planning, projection
from budgetapp import networth as nw
from tests.conftest import csrf

TODAY = date(2026, 1, 10)
START = date(2026, 3, 15)


@pytest.fixture
def plan(conn):
    """$3,000 pay: $1,000 rent, $1,800 saved as cash, $200 invested."""
    cats = {c.name: c.id for c in planning.list_categories(conn)}
    saving = cats["Savings & Investing"]
    add = planning.add_line_item
    return {
        "pay": add(conn, category_id=cats["Income"], name="Pay", amount_cents=300000),
        "rent": add(conn, category_id=cats["Fixed Expenses"], name="Rent", amount_cents=100000),
        "ef": add(conn, category_id=saving, name="Emergency fund", amount_cents=90000,
                  frequency="semimonthly"),
        "index": add(conn, category_id=saving, name="Index funds", amount_cents=20000),
    }


def _save(conn, plan, **kwargs):
    everything = {i.id: (i.amount_cents, i.frequency)
                  for g in planning.grouped(conn) for i in g.items}
    new = {plan["ef"]: (30000, "monthly"), plan["index"]: (85000, "semimonthly")}
    return ahead.save_change(
        conn, name="After the fund", starts_on=START, lines=everything | new, **kwargs
    )


def _balances(conn, saved):
    account = nw.add_account(conn, name="Rainy", type="cash", emergency_fund=True)
    nw.record_balance(conn, account, saved, TODAY)
    broker = nw.add_account(conn, name="Taxable", type="brokerage")
    nw.record_balance(conn, broker, 0, TODAY)


def test_only_the_lines_that_differ_are_saved_and_switched(conn, plan):
    change = ahead.get_change(conn, _save(conn, plan))
    assert [(x.item.name, x.item.monthly_cents, x.after.monthly_cents) for x in change.lines] == [
        ("Emergency fund", 180000, 30000), ("Index funds", 20000, 170000),
    ]
    planning.update_line_item(  # a raise and a rent rise before then carry through
        conn, plan["rent"], category_id=change.lines[0].item.category_id, name="Rent",
        amount_cents=110000, frequency="monthly",
    )
    ahead.switch(conn, change.id)
    now = {i.name: i.monthly_cents for g in planning.grouped(conn) for i in g.items}
    assert now == {"Pay": 300000, "Rent": 110000, "Emergency fund": 30000, "Index funds": 170000}
    assert ahead.list_changes(conn) == []


def test_due_on_its_date_or_sooner_when_the_fund_fills(conn, plan):
    from budgetapp import goals

    change = ahead.get_change(conn, _save(conn, plan, when_fund_full=True))
    fund = goals.EmergencyFund(3, 100000, 250000, ["Rainy"])
    assert change.due(TODAY, fund) is None
    assert change.due(START, fund) == "date"
    full = goals.EmergencyFund(3, 100000, 300000, ["Rainy"])
    assert change.due(TODAY, full) == "full"
    assert change.due(TODAY, goals.EmergencyFund(3, 0, 0, [])) is None  # no target set up yet
    ahead.save_change(conn, change_id=change.id, name="Dated", starts_on=START,
                      lines={plan["ef"]: (0, "monthly")})
    assert ahead.get_change(conn, change.id).due(TODAY, full) is None  # not watching the fund


def test_the_projection_moves_to_the_new_plan_in_its_first_full_month(conn, plan):
    _balances(conn, 0)
    before = projection.project(conn, today=TODAY, months=5)
    _save(conn, plan)
    p = projection.project(conn, today=TODAY, months=5)
    # Starts Mar 15, so April (counted on May 1) is its first full month.
    assert [(x.when.month, x.cash_cents, x.invested_cents) for x in p.points[1:]] == [
        (2, 180000, 20000), (3, 360000, 40000), (4, 540000, 60000),
        (5, 570000, 230000), (6, 600000, 400000),
    ]
    assert p.end.net_cents == before.end.net_cents  # moved between pots, not made
    assert (p.to_cash_cents, p.to_invest_cents) == (180000, 20000)  # today's plan
    assert [c.name for c in p.changes] == ["After the fund"]
    assert projection.project(conn, today=TODAY, months=2).changes == ()


def test_bad_changes_are_refused(conn, plan):
    same = {plan["rent"]: (100000, "monthly")}
    for kwargs, message in (
        (dict(name="", lines={plan["rent"]: (1, "monthly")}), "name"),
        (dict(name="x", lines=same), "at least one"),
        (dict(name="x", lines={plan["rent"]: (-1, "monthly")}), "negative"),
        (dict(name="x", lines={plan["rent"]: (1, "hourly")}), "frequency"),
        (dict(name="x", lines={999: (1, "monthly")}), "no longer exists"),
    ):
        with pytest.raises(ValueError, match=message):
            ahead.save_change(conn, starts_on=START, **kwargs)
    with pytest.raises(LookupError):
        ahead.switch(conn, 5)


def test_deleting_a_line_takes_it_out_of_the_change(conn, plan):
    change_id = _save(conn, plan)
    planning.delete_line_item(conn, plan["index"])
    assert [x.item.name for x in ahead.get_change(conn, change_id).lines] == ["Emergency fund"]


def test_plan_ahead_in_the_app(unlocked_client, store):
    token = csrf(unlocked_client)
    with store.write() as conn:
        cats = {c.name: c.id for c in planning.list_categories(conn)}
        rent = planning.add_line_item(
            conn, category_id=cats["Fixed Expenses"], name="Rent", amount_cents=100000
        )
    form = {"csrf_token": token, "name": "New place", "starts_on": "2999-01-01",
            f"amount-{rent}": "1,250.00", f"frequency-{rent}": "monthly"}
    assert unlocked_client.get("/budget/ahead").status_code == 200
    unlocked_client.post("/budget/ahead", data=form)
    with store.read() as conn:
        [change] = ahead.list_changes(conn)
    page = unlocked_client.get("/budget/").data
    assert b"New place" in page and b"$1,250.00" in page and b"Starts 2999-01-01" in page
    assert b"Time to switch" not in unlocked_client.get("/").data

    url = f"/budget/ahead/{change.id}"
    assert unlocked_client.get(url).status_code == 200
    unlocked_client.post(url, data=form | {"starts_on": "2020-01-01"})  # already due
    assert b"New place" in unlocked_client.get("/").data
    assert b"New place" in unlocked_client.get("/trends/").data
    unlocked_client.post(url, data=form | {f"amount-{rent}": "lots"})  # refused, nothing lost
    unlocked_client.post(url + "/switch", data={"csrf_token": token})
    with store.read() as conn:
        assert ahead.list_changes(conn) == []
        assert [i.amount_cents for g in planning.grouped(conn) for i in g.items] == [125000]
    assert unlocked_client.post(url + "/delete", data={"csrf_token": token}).status_code == 404
