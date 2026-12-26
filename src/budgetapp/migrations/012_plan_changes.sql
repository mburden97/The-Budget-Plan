-- Planned changes: a future version of the plan (see ahead.py). Only the lines that will differ
-- are stored; the rest of the plan is whatever it is when the user switches.
CREATE TABLE plan_changes (
    id             INTEGER PRIMARY KEY,
    name           TEXT NOT NULL,
    starts_on      TEXT NOT NULL,                      -- 'YYYY-MM-DD'
    when_fund_full INTEGER NOT NULL DEFAULT 0 CHECK (when_fund_full IN (0, 1))
);

CREATE TABLE plan_change_lines (
    change_id    INTEGER NOT NULL REFERENCES plan_changes(id) ON DELETE CASCADE,
    line_item_id INTEGER NOT NULL REFERENCES line_items(id) ON DELETE CASCADE,
    amount_cents INTEGER NOT NULL CHECK (amount_cents >= 0),
    frequency    TEXT NOT NULL,
    PRIMARY KEY (change_id, line_item_id)
);
