"""Commute alert checker, run by GitHub Actions (.github/workflows/checks.yml). Python standard library only.

Reads events.json, which the page in docs/ edits. For each event it looks at the MTA's alerts for the
event's lines 60, 30 and 10 minutes before the start, and sends anything new to the phone through ntfy.sh,
using the topic in the NTFY_TOPIC environment variable. Nothing posted means no notification.

It also records every alert the MTA posts, on every line, and every check it makes, in a SQLite database
(schema.sql). The data is saved as history.sql every hour; on GitHub Actions it is committed to the repo.

Usage: python3 check.py [--minutes N]   (keeps looking every 30 seconds for N minutes)
"""
import json
import os
import sqlite3
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

TZ = ZoneInfo("America/New_York")
ALERTS = "https://api-endpoint.mta.info/Dataservice/mtagtfsfeeds/camsys%2Fsubway-alerts.json"
CHECKS = (60, 30, 10)  # minutes before each event
SKIP = ("Station Notice", "Information Outage")  # about single stations, not the line
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
TOPIC = os.environ.get("NTFY_TOPIC", "").strip()
FMT = "%Y-%m-%d %H:%M:%S"  # how times are stored in the database
HISTORY = "history.sql"


def stamp(t):  # MTA epoch seconds -> database time
    return datetime.fromtimestamp(int(t), TZ).strftime(FMT) if t else None


def english(alert):
    text = next((t["text"] for t in alert["header_text"]["translation"] if t["language"] == "en"), "")
    return " ".join(text.split())


def severity(ie):  # the MTA's ranking for one line: "MTASBWY:E:26" -> 26
    return int(ie.get("transit_realtime.mercury_entity_selector", {}).get("sort_order", "0").split(":")[-1])


def open_db():  # the database lives in memory while running; history.sql is its saved copy
    db = sqlite3.connect(":memory:")
    if os.path.exists(HISTORY):
        with open(HISTORY) as f:
            db.executescript(f.read())
    with open("schema.sql") as f:
        db.executescript(f.read())
    return db


def record(db, feed, now):  # stores every alert in the feed, and marks the ones that are gone as cleared
    for ent in feed["entity"]:
        a = ent["alert"]
        mercury = a.get("transit_realtime.mercury_alert", {})
        db.execute("""INSERT INTO alerts (alert_id, kind, header, created_at, updated_at, first_seen)
                      VALUES (?, ?, ?, ?, ?, ?)
                      ON CONFLICT (alert_id) DO UPDATE SET kind = excluded.kind, header = excluded.header,
                          updated_at = excluded.updated_at, cleared_at = NULL""",
                   (ent["id"], mercury.get("alert_type", ""), english(a), stamp(mercury.get("created_at")),
                    stamp(mercury.get("updated_at")), now.strftime(FMT)))
        db.executemany("""INSERT INTO alert_lines (alert_id, line, severity) VALUES (?, ?, ?)
                          ON CONFLICT DO UPDATE SET severity = excluded.severity""",
                       [(ent["id"], ie["route_id"], severity(ie)) for ie in a.get("informed_entity", []) if "route_id" in ie])
    db.execute("""UPDATE alerts SET cleared_at = ?
                  WHERE cleared_at IS NULL AND alert_id NOT IN (SELECT value FROM json_each(?))""",
               (now.strftime(FMT), json.dumps([ent["id"] for ent in feed["entity"]])))
    db.commit()


def line_alerts(feed, lines, now):  # alerts on any of these lines that are in effect, or about to be
    found = []
    for ent in feed["entity"]:
        a, ts = ent["alert"], now.timestamp()
        mercury = a.get("transit_realtime.mercury_alert", {})
        mine = [ie for ie in a.get("informed_entity", []) if ie.get("route_id") in lines]
        early = mercury.get("display_before_active", 0)  # the MTA shows planned work shortly before it starts
        live = not a.get("active_period") or any(
            int(p.get("start", 0)) - early <= ts and (not p.get("end") or ts <= int(p["end"])) for p in a["active_period"])
        if mine and live and mercury.get("alert_type", "") not in SKIP:
            found.append({"id": ent["id"], "lines": sorted({ie["route_id"] for ie in mine}), "kind": mercury.get("alert_type", ""),
                          "text": english(a), "updated": mercury.get("updated_at") or mercury.get("created_at"),
                          "rank": max(severity(ie) for ie in mine)})
    return sorted(found, key=lambda alert: -alert["rank"])  # worst first, so the title names it


def notify(ev, alerts, minutes):  # one phone notification; returns whether ntfy accepted it
    when = lambda t: datetime.fromtimestamp(t, TZ).strftime("%a %I:%M %p") if t else "?"
    more = f" +{len(alerts) - 1} more" if len(alerts) > 1 else ""
    body = {"topic": TOPIC, "click": "https://www.mta.info/",  # tap to compare with the MTA's Service Status
            "title": f"{', '.join(alerts[0]['lines'])} train: {alerts[0]['kind']}{more} ({ev['name']}, {minutes} min)",
            "message": "\n\n".join(f"{a['kind']}: {a['text']}\nMTA updated: {when(a['updated'])}" for a in alerts)[:3500]}
    try:  # the topic goes in the body, not the URL, so it can't show up in an error or a public log
        urllib.request.urlopen(urllib.request.Request("https://ntfy.sh", json.dumps(body).encode()), timeout=10).close()
        return True
    except Exception as e:
        print(f"  notification failed ({e})", flush=True)
        return False


def look(db, events, now, get_feed):  # runs every check that's due right now
    for ev in events:
        lines = set(ev.get("lines", "").upper().replace(",", " ").split())
        days = [d.strip()[:3].title() for d in ev.get("days", "").replace(",", " ").split()] or DAYS
        h, m = map(int, ev["time"].split(":"))
        for day in (now, now + timedelta(days=1)):  # tomorrow too, for events just after midnight
            start = day.replace(hour=h, minute=m, second=0, microsecond=0)
            for minutes in CHECKS:
                due, event = start - timedelta(minutes=minutes), (ev["name"], start.strftime(FMT))
                if start.strftime("%a") not in days or not due <= now < due + timedelta(minutes=2):
                    continue
                if db.execute("SELECT 1 FROM checks WHERE event = ? AND event_start = ? AND minutes_before = ?",
                              (*event, minutes)).fetchone():
                    continue  # already done
                sent = {row[0] for row in db.execute("""SELECT alert_id FROM check_alerts JOIN checks USING (check_id)
                                                        WHERE event = ? AND event_start = ?""", event)}
                new = [a for a in line_alerts(get_feed(), lines, now) if a["id"] not in sent]
                if new and TOPIC and not notify(ev, new, minutes):
                    continue  # not recorded, so the next look, 30 seconds later, tries again
                check = db.execute("""INSERT INTO checks (event, event_start, minutes_before, lines, checked_at, notified)
                                      VALUES (?, ?, ?, ?, ?, ?)""",
                                   (*event, minutes, " ".join(sorted(lines)), now.strftime(FMT), int(bool(new and TOPIC))))
                db.executemany("INSERT INTO check_alerts (check_id, alert_id) VALUES (?, ?)",
                               [(check.lastrowid, a["id"]) for a in new])
                db.commit()
                print(f"{now:%a %H:%M} {ev['name']}, {minutes} min before: "
                      + (" | ".join(f"{a['kind']}: {a['text']}" for a in new) or "nothing new"), flush=True)


def git(*args):
    return subprocess.run(["git", *args], capture_output=True, text=True)


def save(db):  # writes history.sql; on GitHub Actions also commits and pushes it
    with open(HISTORY, "w") as f:
        f.write("\n".join(db.iterdump()) + "\n")
    if os.environ.get("GITHUB_ACTIONS") and git("status", "--porcelain", HISTORY).stdout:
        git("add", HISTORY)
        git("commit", "-q", "-m", "Save alert history")
        git("pull", "-q", "--rebase")
        pushed = git("push", "-q")
        print("history saved" if pushed.returncode == 0 else f"history push failed: {pushed.stderr.strip()}", flush=True)


def main():
    minutes = float(sys.argv[sys.argv.index("--minutes") + 1]) if "--minutes" in sys.argv else 0
    stop, db = time.time() + minutes * 60, open_db()
    fetched = saved = time.time()
    fetched -= 120  # record the feed on the first look
    print(f"Phone notifications: {'on' if TOPIC else 'off (NTFY_TOPIC is not set)'}", flush=True)
    while True:
        git("pull", "-q", "--rebase", "--autostash")  # picks up events saved from the page
        now, feed = datetime.now(TZ), None

        def get_feed():  # fetches the feed at most once per look, and records it
            nonlocal feed, fetched
            if feed is None:
                feed = json.load(urllib.request.urlopen(ALERTS, timeout=30))
                record(db, feed, now)
                fetched = time.time()
            return feed

        try:
            if time.time() - fetched >= 120:  # the history gets a fresh look every 2 minutes
                get_feed()
            with open("events.json") as f:
                look(db, json.load(f), now, get_feed)
        except Exception as e:  # e.g. the MTA is unreachable: the next look tries again
            print(f"look failed: {e}", flush=True)
        done = time.time() >= stop
        if done or time.time() - saved >= 3600:
            save(db)
            saved = time.time()
        if done:
            break
        time.sleep(30)


if __name__ == "__main__":
    main()
