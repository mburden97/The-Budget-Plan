"""Planned changes: a future version of the budget plan, saved now and switched to later.

A change holds only the lines that will differ, so edits to the rest of the plan before then
carry through. It never applies itself: the home page says when it's time (its start date
arrives, or the emergency fund reaches its target if asked to watch for that) and the user
switches. The net worth projection counts it from its first full month.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date

from budgetapp import goals, planning


@dataclass(frozen=True)
class ChangedLine:
    item: planning.LineItem  # as it is in the plan today
    category_name: str
    amount_cents: int
    frequency: str

    @property
    def after(self) -> planning.LineItem:
        return replace(self.item, amount_cents=self.amount_cents, frequency=self.frequency)

    @property
    def difference_cents(self) -> int:
        """Per month."""
        return self.after.monthly_cents - self.item.monthly_cents


@dataclass(frozen=True)
class PlanChange:
    id: int
    name: str
    starts_on: date
    when_fund_full: bool  # also due as soon as the emergency fund reaches its target
    lines: tuple[ChangedLine, ...]

    def due(self, today: date, fund: goals.EmergencyFund) -> str | None:
        """Why it's time to switch ("full" or "date"), or None if it isn't yet."""
        if self.when_fund_full and 0 < fund.target_cents <= fund.saved_cents:
            return "full"
        return "date" if today >= self.starts_on else None


def list_changes(conn: sqlite3.Connection) -> list[PlanChange]:
    """Soonest first."""
    items = {
        item.id: (item, group.category.name)
        for group in planning.grouped(conn) for item in group.items
    }
    lines: dict[int, list[ChangedLine]] = {}
    for row in conn.execute(
        "SELECT change_id, line_item_id, amount_cents, frequency FROM plan_change_lines"
    ):
        item, category = items[row["line_item_id"]]
        lines.setdefault(row["change_id"], []).append(
            ChangedLine(item, category, row["amount_cents"], row["frequency"])
        )
    order = {item_id: i for i, item_id in enumerate(items)}
    return [
        PlanChange(
            row["id"], row["name"], date.fromisoformat(row["starts_on"]),
            bool(row["when_fund_full"]),
            tuple(sorted(lines.get(row["id"], []), key=lambda line: order[line.item.id])),
        )
        for row in conn.execute(
            "SELECT id, name, starts_on, when_fund_full FROM plan_changes ORDER BY starts_on, id"
        )
    ]


def get_change(conn: sqlite3.Connection, change_id: int) -> PlanChange:
    found = next((c for c in list_changes(conn) if c.id == change_id), None)
    if found is None:
        raise LookupError(f"Planned change {change_id} not found.")
    return found


def save_change(
    conn: sqlite3.Connection,
    *,
    name: str,
    starts_on: date,
    lines: dict[int, tuple[int, str]],
    when_fund_full: bool = False,
    change_id: int | None = None,
) -> int:
    """Save a change from the plan as it should be then: {line id: (cents, frequency)}.

    Lines that match today's plan are left out. Replaces the change with `change_id`.
    """
    name = " ".join((name or "").split())
    if not name:
        raise ValueError("Give the change a name, e.g. After the emergency fund.")
    if len(name) > 60:
        raise ValueError("The name must be 60 characters or fewer.")
    today = {item.id: item for group in planning.grouped(conn) for item in group.items}
    changed = {}
    for item_id, (cents, frequency) in lines.items():
        if item_id not in today:
            raise ValueError("A budget line in this change no longer exists.")
        if cents < 0:
            raise ValueError("Amounts can't be negative.")
        if frequency not in planning.FREQUENCIES:
            raise ValueError("Unknown frequency.")
        if (cents, frequency) != (today[item_id].amount_cents, today[item_id].frequency):
            changed[item_id] = (cents, frequency)
    if not changed:
        raise ValueError("Change at least one amount; everything matches today's plan.")
    if change_id is None:
        change_id = conn.execute(
            "INSERT INTO plan_changes (name, starts_on, when_fund_full) VALUES (?, ?, ?)",
            (name, starts_on.isoformat(), int(when_fund_full)),
        ).lastrowid
    else:
        get_change(conn, change_id)
        conn.execute(
            "UPDATE plan_changes SET name = ?, starts_on = ?, when_fund_full = ? WHERE id = ?",
            (name, starts_on.isoformat(), int(when_fund_full), change_id),
        )
        conn.execute("DELETE FROM plan_change_lines WHERE change_id = ?", (change_id,))
    conn.executemany(
        "INSERT INTO plan_change_lines (change_id, line_item_id, amount_cents, frequency) "
        "VALUES (?, ?, ?, ?)",
        [(change_id, item_id, *value) for item_id, value in changed.items()],
    )
    return change_id


def delete_change(conn: sqlite3.Connection, change_id: int) -> None:
    get_change(conn, change_id)
    conn.execute("DELETE FROM plan_change_lines WHERE change_id = ?", (change_id,))
    conn.execute("DELETE FROM plan_changes WHERE id = ?", (change_id,))


def switch(conn: sqlite3.Connection, change_id: int) -> PlanChange:
    """Make the change today's plan, and drop it from the list."""
    change = get_change(conn, change_id)
    for line in change.lines:
        item = line.after
        planning.update_line_item(
            conn, item.id, category_id=item.category_id, name=item.name,
            amount_cents=item.amount_cents, frequency=item.frequency, notes=item.notes,
        )
    delete_change(conn, change_id)
    return change


def groups_after(
    groups: list[planning.Group], changes: Iterable[PlanChange]
) -> list[planning.Group]:
    """The plan once `changes` have been switched to, in order."""
    after = {line.item.id: line for change in changes for line in change.lines}
    return [
        planning.Group(
            group.category,
            [
                replace(item, amount_cents=after[item.id].amount_cents,
                        frequency=after[item.id].frequency) if item.id in after else item
                for item in group.items
            ],
        )
        for group in groups
    ]
