-- Questions about the alert history. Run them all with:  cat history.sql queries.sql | sqlite3 -table
-- (or paste one into any SQLite tool after loading history.sql). Times are New York local time.

-- 1. Which lines get the most alerts? Ranked, with delays and planned work split out.
SELECT al.line,
       COUNT(*)                                         AS alerts,
       SUM(a.kind LIKE '%Delay%')                       AS delays,
       SUM(a.kind LIKE 'Planned%')                      AS planned_work,
       RANK() OVER (ORDER BY COUNT(*) DESC)             AS rank
FROM alerts a
JOIN alert_lines al USING (alert_id)
GROUP BY al.line
ORDER BY rank, al.line;

-- 2. How long do unplanned problems last on each line, once cleared? (lines with 3+ of them)
SELECT al.line,
       COUNT(*)              AS problems,
       ROUND(AVG(d.minutes)) AS avg_minutes,
       MAX(d.minutes)        AS longest_minutes
FROM alert_durations d
JOIN alert_lines al USING (alert_id)
WHERE NOT d.planned AND d.minutes IS NOT NULL
GROUP BY al.line
HAVING COUNT(*) >= 3
ORDER BY avg_minutes DESC;

-- 3. What time of day do delays get posted?
SELECT strftime('%H:00', posted_at) AS hour,
       COUNT(*)                     AS delays
FROM alert_durations
WHERE kind LIKE '%Delay%'
GROUP BY hour
ORDER BY hour;

-- 4. Which day of the week has the most delays?
SELECT substr('SunMonTueWedThuFriSat', 1 + 3 * strftime('%w', posted_at), 3) AS day,
       COUNT(*)                                                            AS delays,
       COUNT(DISTINCT date(posted_at))                                     AS days_recorded,
       ROUND(1.0 * COUNT(*) / COUNT(DISTINCT date(posted_at)), 1)          AS delays_per_day
FROM alert_durations
WHERE kind LIKE '%Delay%'
GROUP BY strftime('%w', posted_at)
ORDER BY strftime('%w', posted_at);

-- 5. Daily trend: delays per day, change from the day before, and a 7-day moving average.
WITH daily AS (
    SELECT date(posted_at) AS day, COUNT(*) AS delays
    FROM alert_durations
    WHERE kind LIKE '%Delay%'
    GROUP BY day
)
SELECT day,
       delays,
       delays - LAG(delays) OVER (ORDER BY day)                  AS change,
       ROUND(AVG(delays) OVER (ORDER BY day ROWS 6 PRECEDING), 1) AS avg_7_days
FROM daily
ORDER BY day;

-- 6. My events: how often did a check find something worth sending?
SELECT event,
       COUNT(*)                                 AS checks,
       SUM(notified)                            AS notifications,
       ROUND(100.0 * SUM(notified) / COUNT(*))  AS percent_with_news
FROM checks
GROUP BY event
ORDER BY percent_with_news DESC;

-- 7. Are the later checks worth it? Alerts that were first sent at each check.
SELECT c.minutes_before                              AS check_minutes_before,
       COUNT(ca.alert_id)                            AS alerts_first_sent,
       ROUND(100.0 * COUNT(ca.alert_id) / SUM(COUNT(ca.alert_id)) OVER (), 1) AS percent
FROM checks c
LEFT JOIN check_alerts ca USING (check_id)
GROUP BY c.minutes_before
ORDER BY c.minutes_before DESC;

-- 8. The 10 longest unplanned problems, with every line they hit.
SELECT d.minutes,
       d.posted_at,
       (SELECT group_concat(line, ' ') FROM alert_lines al WHERE al.alert_id = d.alert_id) AS lines,
       a.header
FROM alert_durations d
JOIN alerts a USING (alert_id)
WHERE NOT d.planned AND d.minutes IS NOT NULL
ORDER BY d.minutes DESC
LIMIT 10;
