"""Alerts by code, never a model, so they work while the model is down.

One `alerts` row per occurrence of a problem, at most one open per key:
- `sync:mfp`, `sync:hevy`: the source's last sync attempt failed.
- `stale:mfp`, `stale:hevy`: no sync at all for STALE_HOURS (a failing source
  has `sync:` instead, which says since when it last worked).
- `stale:health`: the Apple Health export's newest step sample is older than
  STALE_HOURS (read from the api's step db, state/health/steps.db).
- `model` and any other key: opened and resolved by other modules.

`due_messages` hands out the texts to send: an open alert at most once a day
per key, and one "resolved" line for an alert that was sent.
"""

import datetime
import sqlite3
from pathlib import Path
from typing import Any

from .config import Settings
from .db import Database

STALE_HOURS = 36
FAIL_GRACE = datetime.timedelta(hours=2)  # a one-off error that the next sync fixes stays quiet
RESEND = datetime.timedelta(days=1)
SOURCES = (("mfp", "MFP"), ("hevy", "Hevy"))


def check(db: Database, now: datetime.datetime, settings: Settings, steps_db: Path | None = None) -> None:
    """Open, keep or resolve the sync and health-export alerts from the data.
    `steps_db` defaults to the api's step db next to the coach's state dir."""
    limit = now - datetime.timedelta(hours=STALE_HOURS)
    for source, label in SOURCES:
        row = db.one("SELECT * FROM sync_state WHERE source = ?", (source,))
        attempted = row is not None and row["last_attempt_at"] is not None
        failing = attempted and row["last_attempt_at"] != row["last_success_at"]
        good = row["last_success_at"] if attempted else None
        if failing and (good is None or _time(good) < now - FAIL_GRACE):
            since = _when(row["last_success_at"], now) if row["last_success_at"] else "never"
            open(db, f"sync:{source}", f"{label} sync failing: {row['last_error']}. Last good sync: {since}.", now)
        else:
            resolve(db, f"sync:{source}", now)
        if attempted and not failing and _time(row["last_success_at"]) < limit:
            open(db, f"stale:{source}", f"{label} hasn't synced since {_when(row['last_success_at'], now)}.", now)
        else:
            resolve(db, f"stale:{source}", now)

    newest = newest_step_sample(steps_db or settings.state_dir.parent / "health" / "steps.db")
    if newest is False:
        return  # couldn't read the step db: leave the alert as it is
    if newest is None or newest < limit:
        since = f"since {_when(newest.isoformat(), now)}" if newest else "at all"
        open(db, "stale:health", f"No steps from the Apple Health export {since}.", now)
    else:
        resolve(db, "stale:health", now)


def newest_step_sample(path: Path) -> datetime.datetime | None | bool:
    """End of the newest step sample in the api's step db; None if there is
    none (or no db), False if the db couldn't be read."""
    if not path.exists():
        return None
    try:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            end = con.execute("SELECT MAX(end) FROM steps").fetchone()[0]
        finally:
            con.close()
    except sqlite3.Error:
        return False
    return _time(end) if end else None


def open(db: Database, key: str, text: str, now: datetime.datetime) -> None:
    """Open an alert for `key`, or keep the open one (its text updated)."""
    if db.one("SELECT 1 FROM alerts WHERE key = ? AND resolved_at IS NULL", (key,)):
        db.execute("UPDATE alerts SET text = ? WHERE key = ? AND resolved_at IS NULL", (text, key))
    else:
        db.execute("INSERT INTO alerts (key, text, opened_at) VALUES (?, ?, ?)", (key, text, now.isoformat()))


def resolve(db: Database, key: str, now: datetime.datetime) -> None:
    """Close the open alert for `key`, if any."""
    db.execute("UPDATE alerts SET resolved_at = ? WHERE key = ? AND resolved_at IS NULL", (now.isoformat(), key))


def due_messages(db: Database, now: datetime.datetime) -> list[str]:
    """Texts to send now, marked as sent: a "resolved" line once for each
    resolved alert that had been sent, and each open alert unless its key was
    sent within the last day."""
    out = []
    for row in db.all("SELECT id, text FROM alerts WHERE resolved_at IS NOT NULL AND last_sent_at IS NOT NULL"
                      " AND resolved_sent_at IS NULL ORDER BY id"):
        out.append(f"Resolved: {row['text']}")
        db.execute("UPDATE alerts SET resolved_sent_at = ? WHERE id = ?", (now.isoformat(), row["id"]))
    for row in db.all("SELECT id, key, text FROM alerts WHERE resolved_at IS NULL ORDER BY id"):
        last = db.value("SELECT MAX(last_sent_at) FROM alerts WHERE key = ?", (row["key"],))
        if last is None or now - _time(last) >= RESEND:
            out.append(f"Alert: {row['text']}")
            db.execute("UPDATE alerts SET last_sent_at = ? WHERE id = ?", (now.isoformat(), row["id"]))
    return out


def open_alerts(db: Database) -> list[dict[str, Any]]:
    """The open alerts, oldest first, for the web banner."""
    return [dict(r) for r in db.all("SELECT key, text, opened_at FROM alerts WHERE resolved_at IS NULL ORDER BY id")]


def _time(iso: str) -> datetime.datetime:
    t = datetime.datetime.fromisoformat(iso.replace("Z", "+00:00"))
    return t if t.tzinfo else t.astimezone()


def _when(iso: str, now: datetime.datetime) -> str:
    t = _time(iso).astimezone(now.tzinfo)
    return f"{t:%a} {t.day} {t:%b %H:%M}"
