from datetime import date, timedelta
from decimal import Decimal

from budgetapp import cashflow, loans, planning
from budgetapp import networth as nw
from budgetapp import transactions as tx

TODAY = date(2026, 9, 14)


def _add(conn, account, day, description, cents):
    tx.add_transaction(
        conn, posted_on=day, description=description, amount_cents=cents, account_id=account
    )


def _setup(conn):
    cats = {c.name: c.id for c in planning.list_categories(conn)}
    everyday = nw.add_account(conn, name="Everyday", type="cash")
    nw.record_balance(conn, everyday, 50000, date(2026, 9, 13))
    savings = nw.add_account(conn, name="Rainy", type="cash", emergency_fund=True)
    for day in (3, 5, 7, 9, 11):  # busier, but emergency savings isn't the everyday account
        _add(conn, savings, date(2026, 9, day), "INTEREST", 100)
    for month, day in ((8, 1), (8, 15), (8, 29), (9, 12)):
        _add(conn, everyday, date(2026, month, day), "ACME PAYROLL PPD 123", 200000)
    for month, day in ((6, 20), (7, 21), (8, 20)):
        _add(conn, everyday, date(2026, month, day), "CARD CO AUTOPAY", -80000)
    rent = planning.add_line_item(
        conn, category_id=cats["Fixed Expenses"], name="Rent", amount_cents=130000
    )
    tx.add_rule(conn, pattern="RENTCO ONLINE PMT", line_item_id=rent)
    for month in (6, 7, 8, 9):
        _add(conn, everyday, date(2026, month, 3), "RENTCO ONLINE PMT 77X", -130000)
    card = planning.add_line_item(
        conn, category_id=cats["Debt Payments"], name="Store card", amount_cents=48000
    )
    tx.add_rule(conn, pattern="LENDER PMT", line_item_id=card)
    for month in (6, 7, 8):  # paid unevenly; the Loans page has the plan
        _add(conn, everyday, date(2026, month, 25), "LENDER PMT 991", -30000)
    loans.create_loan(
        conn, name="Store card", balance_cents=500000, annual_rate=Decimal(0),
        min_payment_cents=48000, payment_day=25, as_of=date(2026, 9, 13),
    )
    for day in (1, 5, 9):  # to a friend, every few days: not a schedule
        _add(conn, everyday, date(2026, 9, day), "Zelle payment to Pat", -2000)
    return everyday


def test_forecast_lays_out_the_next_two_weeks(conn):
    _setup(conn)
    result = cashflow.forecast(conn, TODAY)
    assert (result.account, result.start_cents, result.balance_as_of, result.counted) == (
        "Everyday", 50000, date(2026, 9, 13), 0,
    )
    assert [(e.when, e.label, e.amount_cents, e.balance_cents) for e in result.events] == [
        (date(2026, 9, 20), "Card Co Autopay", -80000, -30000),
        (date(2026, 9, 25), "Store card", -48000, -78000),  # the loan's planned payment
        (date(2026, 9, 26), "Acme Payroll Ppd", 200000, 122000),
    ]  # rent is next due Oct 3, outside the window; payments to Pat aren't a schedule
    assert result.short.when == date(2026, 9, 20) and result.low_cents == -78000


def test_newer_transactions_count_and_stopped_bills_drop_out(conn):
    everyday = _setup(conn)
    _add(conn, everyday, date(2026, 9, 14), "COFFEE SHOP", -450)  # after the recorded balance
    result = cashflow.forecast(conn, TODAY)
    assert (result.start_cents, result.counted) == (49550, 1)
    later = cashflow.forecast(conn, date(2026, 11, 20), days=7)  # no payroll since Sep 12
    assert all(e.label != "Acme Payroll Ppd" for e in later.events)


def test_no_everyday_account(conn):
    assert cashflow.forecast(conn, TODAY) is None
    daily = cashflow.Recurring("Rent", "monthly", 30, -1000, date(2026, 1, 31))
    assert daily.between(date(2026, 1, 31), date(2026, 4, 30)) == [
        date(2026, 2, 28), date(2026, 3, 31), date(2026, 4, 30),
    ]


def _paid_on(conn, days, description="NEWCO PAYROLL"):
    account = nw.add_account(conn, name="Everyday", type="cash")
    for day in days:
        _add(conn, account, day, description, 150000)
    return account


def test_pay_on_the_1st_and_15th_is_not_mistaken_for_every_two_weeks(conn):
    # Aug 1 and 15 were Saturdays, so both were paid the Friday before.
    account = _paid_on(conn, [
        date(2026, 7, 1), date(2026, 7, 15), date(2026, 7, 31), date(2026, 8, 14),
        date(2026, 9, 1), date(2026, 9, 15),
    ])
    [pay] = cashflow.recurring(conn, account, date(2026, 9, 16))
    assert (pay.cadence, pay.pay_days) == ("twice a month", (1, 15))
    # Two weeks on from Sep 15 would be Sep 29, two days too early.
    assert pay.between(date(2026, 9, 15), date(2026, 10, 31)) == [
        date(2026, 10, 1), date(2026, 10, 15),
    ]


def test_a_check_paid_early_is_not_expected_again(conn):
    account = _paid_on(conn, [
        date(2026, 6, 15), date(2026, 7, 1), date(2026, 7, 15), date(2026, 7, 31),
    ])
    [pay] = cashflow.recurring(conn, account, date(2026, 7, 31))
    assert pay.last == date(2026, 8, 1)  # Friday's check was the one for Saturday the 1st
    assert pay.between(date(2026, 7, 31), date(2026, 8, 20)) == [date(2026, 8, 15)]


def test_the_15th_and_last_day_follow_the_length_of_the_month(conn):
    account = _paid_on(conn, [
        date(2026, 3, 13), date(2026, 3, 31), date(2026, 4, 15), date(2026, 4, 30),
        date(2026, 5, 15),
    ])
    [pay] = cashflow.recurring(conn, account, date(2026, 5, 16))
    assert pay.pay_days == (15, 31)
    assert pay.between(date(2026, 5, 15), date(2026, 6, 30)) == [
        date(2026, 5, 31), date(2026, 6, 15), date(2026, 6, 30),
    ]


def test_every_two_weeks_still_is_and_stopped_pay_drops_out(conn):
    fridays = [date(2026, 6, 5) + timedelta(days=14 * k) for k in range(7)]
    account = _paid_on(conn, fridays)
    [pay] = cashflow.recurring(conn, account, date(2026, 8, 29))
    assert (pay.cadence, pay.pay_days) == ("every 2 weeks", ())
    for day in (date(2026, 7, 1), date(2026, 7, 15), date(2026, 7, 31), date(2026, 8, 14)):
        _add(conn, account, day, "OLDJOB PAYROLL", 90000)
    labels = {r.label for r in cashflow.recurring(conn, account, date(2026, 9, 12))}
    assert labels == {"Newco Payroll"}


def test_the_plans_pay_frequency_settles_a_history_that_reads_both_ways(conn):
    # Both paydays fell on weekends all through this stretch: every gap is exactly 14 days.
    account = _paid_on(conn, [date(2026, 2, 13), date(2026, 2, 27), date(2026, 3, 13)])
    today = date(2026, 3, 14)
    [pay] = cashflow.recurring(conn, account, today)
    assert pay.cadence == "every 2 weeks"

    income = {c.name: c.id for c in planning.list_categories(conn)}["Income"]
    planning.add_line_item(
        conn, category_id=income, name="Pay", amount_cents=150000, frequency="semimonthly"
    )
    [pay] = cashflow.recurring(conn, account, today)
    assert (pay.cadence, pay.pay_days) == ("twice a month", (1, 15))
    assert pay.between(today, date(2026, 4, 10)) == [date(2026, 4, 1)]  # not Mar 27
