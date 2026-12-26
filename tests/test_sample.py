from datetime import date

import pytest

from budgetapp import ahead, cashflow, cli, loans, planning, sample
from budgetapp import networth as nw
from budgetapp import transactions as tx
from budgetapp.store import Store
from budgetapp.web import create_app
from tests.conftest import FAST_KDF, PORT

TODAY = date(2026, 9, 14)


@pytest.mark.parametrize("today", [TODAY, date(2026, 12, 31), date(2027, 3, 1), date(2028, 2, 29)])
def test_sample_fills_every_page_and_balances(conn, today):
    planning.add_starter_lines(conn)
    before = len([i for g in planning.grouped(conn) for i in g.items])
    assert sample.load(conn, today) > 150
    groups = planning.grouped(conn)
    names = [i.name for g in groups for i in g.items]
    assert len(names) == len(set(names)) == before + 3  # starter lines reused, three added
    assert planning.summarize(groups).unallocated_cents >= 0  # the plan doesn't overspend
    assert len(loans.list_loans(conn)) == 2
    [change] = ahead.list_changes(conn)
    then = planning.summarize(ahead.groups_after(groups, [change]))
    assert then.unallocated_cents == planning.summarize(groups).unallocated_cents
    assert all(loans.promo_check(x, today).on_track for x in loans.list_loans(conn)
               if x.promo_ends_on)
    assert conn.execute("SELECT MAX(posted_on) FROM transactions").fetchone()[0] <= str(today)
    assert len(nw.history(conn, today=today, max_points=13)) >= sample.MONTHS


def test_sample_pay_is_forecast_on_its_real_paydays(conn):
    sample.load(conn, TODAY)
    account = cashflow.everyday_account(conn, TODAY)
    assert account.name == "Everyday Checking"
    [pay] = [r for r in cashflow.recurring(conn, account.id, TODAY) if r.amount_cents > 0]
    assert (pay.cadence, pay.pay_days) == ("twice a month", (1, 15))
    result = cashflow.forecast(conn, TODAY)
    assert date(2026, 9, 15) in [e.when for e in result.events if e.amount_cents > 0]


def test_sample_never_mixes_into_existing_data(conn):
    tx.add_transaction(conn, posted_on=TODAY, description="MINE", amount_cents=-100)
    with pytest.raises(ValueError, match="already has transactions"):
        sample.load(conn, TODAY)
    assert nw.list_accounts(conn) == []


def test_sample_flag_needs_dev_mode(capsys):
    assert cli.parse_args(["--dev", "--sample"]).sample
    with pytest.raises(SystemExit):
        cli.parse_args(["--sample"])
    assert "only works with --dev" in capsys.readouterr().err


def test_dev_vault_with_sample_opens_without_a_recovery_warning(tmp_path):
    store = Store(tmp_path / "budget.vault", kdf=FAST_KDF)
    cli.prepare_dev_vault(store)
    assert "Added" in cli.add_sample(store)
    assert "already has transactions" in cli.add_sample(store)  # a second run changes nothing
    app = create_app(store, port=PORT, dev=True)
    app.config.update(TESTING=True, SERVER_NAME=f"127.0.0.1:{PORT}")
    client = app.test_client()
    home = client.get("/").data
    assert b"Everyday Checking" in home and b"No recovery code yet" not in home
    for path in ("/budget/", "/budget/actual", "/budget/subscriptions", "/transactions/",
                 "/trends/", "/loans/", "/brokerage/", "/networth/", "/goals/"):
        assert client.get(path).status_code == 200, path
    store.lock()


def test_a_vault_with_a_passphrase_still_gets_the_recovery_warning(unlocked_client):
    assert b"No recovery code yet" in unlocked_client.get("/").data


def test_sample_refuses_a_vault_with_a_passphrase(tmp_path):
    store = Store(tmp_path / "budget.vault", kdf=FAST_KDF)
    store.create("a made-up test passphrase")
    store.lock()
    assert "has a passphrase" in cli.add_sample(store)
