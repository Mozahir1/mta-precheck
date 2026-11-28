# MTA Precheck

Subway alerts on my phone before my events, and a SQL history of every alert the MTA posts.

- **Events page** (`docs/`, GitHub Pages): enter events with days, a start time and the lines you'll ride (e.g. `E F 7`).
- **Checker** (`check.py`, GitHub Actions): 60, 30 and 10 minutes before each event, sends any new delay,
  planned work or service change on those lines to the phone through [ntfy](https://ntfy.sh). Nothing posted, no notification.
- **Alert history** (SQLite): every 2 minutes it records every alert on every line, when it was posted and
  when it cleared, plus every check and what it sent. Python standard library only.

## The database

`schema.sql` has four tables and a view:

| Table | One row per |
| --- | --- |
| `alerts` | alert the MTA posted (kind, wording, posted / updated / cleared times) |
| `alert_lines` | line an alert is on, with the MTA's severity for that line |
| `checks` | check made for an event, and whether it sent a notification |
| `check_alerts` | alert a check sent |
| `alert_durations` (view) | alert, with when it was posted and how many minutes it stayed up |

The data is saved as `history.sql` (committed every hour). `queries.sql` answers questions like which lines
have the most alerts, how long problems last, what time of day and day of week delays happen, a daily trend
with a 7-day moving average, and whether the 30- and 10-minute checks catch anything the 60-minute one didn't.

```bash
cat history.sql queries.sql | sqlite3 -table
```
