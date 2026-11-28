-- Alert history, kept by check.py (SQLite). Times are New York local time, 'YYYY-MM-DD HH:MM:SS'.
-- The data is saved as history.sql. To explore it:  cat history.sql queries.sql | sqlite3 -table

-- Every alert the MTA has posted while the checker was running, on any line.
CREATE TABLE IF NOT EXISTS alerts (
    alert_id   TEXT PRIMARY KEY,             -- the MTA's id, e.g. 'lmm:alert:123456:4' or 'lmm:planned_work:31498'
    kind       TEXT NOT NULL,                -- 'Delays', 'Planned - Stops Skipped', 'Reroute', ...
    header     TEXT NOT NULL,                -- the MTA's wording
    created_at TEXT,                         -- when the MTA posted it
    updated_at TEXT,                         -- when the MTA last changed it
    first_seen TEXT NOT NULL,                -- when the checker first saw it in the feed
    cleared_at TEXT                          -- when it left the feed (NULL while still posted)
);

-- Which lines each alert is on (one alert can cover several lines).
CREATE TABLE IF NOT EXISTS alert_lines (
    alert_id TEXT NOT NULL REFERENCES alerts (alert_id),
    line     TEXT NOT NULL,                  -- 'E', '7', 'GS', ...
    severity INTEGER NOT NULL,               -- the MTA's own ranking for this line; higher is worse
    PRIMARY KEY (alert_id, line)
);

-- Every check the checker made for an event (60, 30 and 10 minutes before it starts).
CREATE TABLE IF NOT EXISTS checks (
    check_id       INTEGER PRIMARY KEY,
    event          TEXT NOT NULL,
    event_start    TEXT NOT NULL,
    minutes_before INTEGER NOT NULL CHECK (minutes_before > 0),
    lines          TEXT NOT NULL,            -- the lines checked, e.g. 'E F'
    checked_at     TEXT NOT NULL,
    notified       INTEGER NOT NULL CHECK (notified IN (0, 1)),  -- 1 = a notification was delivered to ntfy
    UNIQUE (event, event_start, minutes_before)
);

-- The alerts each check sent to the phone (only alerts not already sent for that event).
CREATE TABLE IF NOT EXISTS check_alerts (
    check_id INTEGER NOT NULL REFERENCES checks (check_id),
    alert_id TEXT NOT NULL REFERENCES alerts (alert_id),
    PRIMARY KEY (check_id, alert_id)
);

CREATE INDEX IF NOT EXISTS alert_lines_by_line ON alert_lines (line);
CREATE INDEX IF NOT EXISTS alerts_by_first_seen ON alerts (first_seen);

-- When each alert was posted (the MTA's time when it has one) and how long it stayed up, in minutes
-- (NULL while it is still up).
CREATE VIEW IF NOT EXISTS alert_durations AS
SELECT alert_id, kind, kind LIKE 'Planned%' AS planned,
       COALESCE(created_at, first_seen) AS posted_at, cleared_at,
       CAST(ROUND((julianday(cleared_at) - julianday(COALESCE(created_at, first_seen))) * 24 * 60) AS INTEGER) AS minutes
FROM alerts;
