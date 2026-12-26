"""Made-up finances for trying the app out: `--dev --sample`.

Six months of an invented household, dated back from today so every page has something to
show. Every name, amount and ticker here is fictional. The same day always gives the same
data. Holdings use manual prices, so refreshing prices sends nothing for them.
"""

from __future__ import annotations

import random
import sqlite3
from datetime import date, timedelta
from decimal import Decimal

from budgetapp import ahead, brokerage, goals, loans, networth, planning, transactions
from budgetapp.dates import add_months, day_in_month

MONTHS = 6

# category, line, amount in cents, frequency
PLAN = (
    ("Income", "Paycheck", 215000, "semimonthly"),
    ("Fixed Expenses", "Rent / mortgage", 142500, "monthly"),
    ("Fixed Expenses", "Utilities", 13500, "monthly"),
    ("Fixed Expenses", "Phone", 4500, "monthly"),
    ("Fixed Expenses", "Internet", 6000, "monthly"),
    ("Fixed Expenses", "Insurance", 11800, "monthly"),
    ("Fixed Expenses", "Subscriptions", 4200, "monthly"),
    ("Flexible Expenses", "Groceries", 9500, "weekly"),
    ("Flexible Expenses", "Dining out", 18000, "monthly"),
    ("Flexible Expenses", "Fuel & transit", 12000, "monthly"),
    ("Flexible Expenses", "Entertainment", 7500, "monthly"),
    ("Flexible Expenses", "Shopping", 12500, "monthly"),
    ("Savings & Investing", "Emergency fund", 25000, "semimonthly"),
    ("Savings & Investing", "Index funds", 15000, "monthly"),
    ("Debt Payments", "Car loan", 26500, "monthly"),
    ("Debt Payments", "Furniture card", 20000, "monthly"),
)

# day of month, payee, line, cents, from checking rather than the card
MONTHLY = (
    (3, "MAPLE COURT APARTMENTS RENT", "Rent / mortgage", -142500, True),
    (12, "BRIGHTWIRE INTERNET", "Internet", -6000, True),
    (18, "PEBBLE MOBILE", "Phone", -4500, False),
    (22, "HARBOR MUTUAL INSURANCE", "Insurance", -11800, True),
    (6, "MOVIEBOX STREAMING", "Subscriptions", -1599, False),
    (14, "TUNESTREAM MUSIC", "Subscriptions", -1099, False),
    (20, "CLOUDSHELF STORAGE", "Subscriptions", -299, False),
)

# payees, line, times a month, lowest and highest cents
VARIED = (
    (("GREEN BASKET MARKET", "CORNER GROCER"), "Groceries", 5, 4800, 11800),
    (("NOODLE HOUSE", "TACO PATIO", "SUNRISE CAFE"), "Dining out", 6, 1100, 4600),
    (("FUEL STOP", "METRO TRANSIT"), "Fuel & transit", 4, 1500, 4200),
    (("STARLIGHT CINEMA", "PIXEL ARCADE"), "Entertainment", 2, 1400, 5200),
    (("HOMEWARE BARN", "THREAD & CO"), "Shopping", 2, 2200, 8900),
)


def load(conn: sqlite3.Connection, today: date) -> int:
    """Fill the vault with the sample. Returns the number of transactions added.

    Refuses a vault that already has transactions, so it can't mix into anyone's own data.
    """
    if conn.execute("SELECT 1 FROM transactions LIMIT 1").fetchone():
        raise ValueError("This vault already has transactions, so the sample wasn't added.")
    pick = random.Random(today.toordinal())
    lines = _plan(conn)

    checking = networth.add_account(conn, name="Everyday Checking", type="cash")
    savings = networth.add_account(
        conn, name="Rainy Day Savings", type="cash", emergency_fund=True
    )
    card = networth.add_account(conn, name="Rewards Card", type="credit_card")
    investing = networth.add_account(conn, name="Brokerage", type="brokerage")
    networth.update_account(
        conn, savings, name="Rainy Day Savings", institution="", notes="",
        include_in_net_worth=True, emergency_fund=True, archived=False, apy=Decimal("0.035"),
    )

    added = 0
    for posted, payee, line, cents, account in _history(today, checking, card, pick):
        transactions.add_transaction(
            conn, posted_on=posted, description=payee, amount_cents=cents, account_id=account,
            line_item_id=lines.get(line), excluded=line is None,
        )
        added += 1
    newest = conn.execute(
        "SELECT id FROM transactions WHERE amount_cents < 0 AND excluded = 0 "
        "ORDER BY posted_on DESC, id DESC LIMIT 2"
    ).fetchall()
    for row in newest:  # leave a couple to categorize, as a real import would
        conn.execute("UPDATE transactions SET line_item_id = NULL WHERE id = ?", (row[0],))

    loans.create_loan(
        conn, name="Car loan", balance_cents=742000, annual_rate=Decimal("0.059"),
        min_payment_cents=26500, original_principal_cents=1350000, payment_day=10, as_of=today,
    )
    loans.create_loan(
        conn, name="Furniture card", balance_cents=128000, annual_rate=Decimal(0),
        min_payment_cents=20000, min_rule="percent", min_percent=Decimal("0.03"),
        payment_day=20, promo_ends_on=add_months(today, 8), as_of=today,
    )
    for symbol, name, kind, shares, price, cost, dividend, reinvest in (
        ("SMPLX", "Sample Total Market Fund", "us_stock", "42.5", "118.40", 438000, "0.013", True),
        ("SMPLD", "Sample Dividend Fund", "us_stock", "30", "61.25", 169500, "0.034", False),
        ("SMPLB", "Sample Bond Fund", "bond", "20", "48.10", 98000, "0.041", True),
    ):
        brokerage.add_holding(
            conn, account_id=investing, symbol=symbol, name=name, asset_class=kind,
            shares=Decimal(shares), quote_source="manual", price=Decimal(price),
            cost_basis_cents=cost, dividend_yield=Decimal(dividend), reinvest=reinvest,
        )

    # Month-end balances, climbing to today's, so the net worth chart has a shape.
    for account, now, step in (
        (checking, 186000, 9000), (savings, 612000, 48000), (card, 43000, -3000),
        (investing, None, 21000),
    ):
        if now is None:
            now = networth.get_account(conn, account).balance_cents
        for back in range(MONTHS, 0, -1):
            networth.record_balance(
                conn, account, now - step * back, add_months(today, -back)
            )
        networth.record_balance(conn, account, now, today)

    goals.add_fund(
        conn, name="Car service", target_cents=60000, saved_cents=24000,
        due_date=add_months(today, 5),
    )
    goals.add_fund(
        conn, name="Summer trip", target_cents=120000, saved_cents=35000,
        due_date=add_months(today, 9),
    )
    ahead.save_change(
        conn, name="After the emergency fund", starts_on=add_months(today, 6), when_fund_full=True,
        lines={lines["Emergency fund"]: (5000, "semimonthly"),
               lines["Index funds"]: (55000, "monthly")},
    )
    return added


def _plan(conn: sqlite3.Connection) -> dict[str, int]:
    """Set the sample's planned amounts, reusing starter lines. Returns line name -> id."""
    categories = {c.name: c.id for c in planning.list_categories(conn)}
    existing = {
        (group.category.name, item.name): item.id
        for group in planning.grouped(conn) for item in group.items
    }
    lines = {}
    for category, name, cents, frequency in PLAN:
        item_id = existing.get((category, name))
        if item_id is None:
            item_id = planning.add_line_item(
                conn, category_id=categories[category], name=name, amount_cents=cents,
                frequency=frequency,
            )
        else:
            planning.update_line_item(
                conn, item_id, category_id=categories[category], name=name, amount_cents=cents,
                frequency=frequency,
            )
        lines[name] = item_id
    return lines


def _history(today: date, checking: int, card: int, pick: random.Random) -> list[tuple]:
    """(date, payee, line or None for a transfer, cents, account), oldest first."""
    rows: list[tuple] = []
    first = add_months(today.replace(day=1), -MONTHS)
    for i in range(MONTHS + 1):
        month = add_months(first, i)

        def on(day: int, month: date = month) -> date:
            return day_in_month(month.year, month.month, day)

        for day in (1, 15):
            rows.append((_payday(on(day)), "LANTERN WORKS PAYROLL", "Paycheck", 215000, checking))
            rows.append((on(day + 1), "TRANSFER TO RAINY DAY", "Emergency fund", -25000, checking))
        for day, payee, line, cents, from_checking in MONTHLY:
            rows.append((on(day), payee, line, cents, checking if from_checking else card))
        rows.append((on(9), "CITY UTILITIES", "Utilities", -pick.randint(11200, 15800), checking))
        rows.append((on(10), "WHEELS FINANCE CAR PMT", "Car loan", -26500, checking))
        rows.append((on(20), "OAKLINE FURNITURE CARD PMT", "Furniture card", -20000, checking))
        rows.append((on(16), "BROKERAGE TRANSFER", "Index funds", -15000, checking))
        spent = 0
        for payees, line, times, low, high in VARIED:
            for _ in range(times):
                cents = pick.randint(low, high)
                rows.append((on(pick.randint(1, 28)), pick.choice(payees), line, -cents, card))
                spent += cents
        paid = on(26)
        rows.append((paid, "REWARDS CARD PAYMENT", None, -spent, checking))
        rows.append((paid, "PAYMENT THANK YOU", None, spent, card))
    return sorted((r for r in rows if r[0] <= today), key=lambda r: (r[0], r[1]))


def _payday(due: date) -> date:
    """Pay due on a weekend arrives the Friday before."""
    return due - timedelta(days=max(due.weekday() - 4, 0))
