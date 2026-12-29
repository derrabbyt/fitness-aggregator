"""Steps from the Apple Health export (Marrow), with times.

Every upload to /api/health-data is kept as-is in state/health_inbox/; its
`step_count` samples ({start, end, qty, source}) also go into
state/health/steps.db, keyed by (start, end, source), so overlapping uploads
don't count twice. Rows without start/end (daily totals) are ignored.

A day's steps: each sample is spread evenly over the minutes it covers, and per
minute the highest source counts (two phones, or a phone and a watch, each
record the same walk). Steps inside a run (MFP exercise entries with a start
and minutes) are left out: the run counts on its own, whether or not the phone
was along.
"""

from __future__ import annotations

import datetime
import json
import sqlite3
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterable

from .config import STATE

DB = STATE / "health" / "steps.db"
INBOX = STATE / "health_inbox"
MINUTE = datetime.timedelta(minutes=1)

Window = tuple[datetime.datetime, datetime.datetime]


def _parse(value: str) -> datetime.datetime:
    t = datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
    return t if t.tzinfo else t.astimezone()


def _connect(db: Path = DB) -> sqlite3.Connection:
    db.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db)
    con.execute(
        "CREATE TABLE IF NOT EXISTS steps (start TEXT, end TEXT, source TEXT, qty REAL,"
        " PRIMARY KEY (start, end, source))"
    )
    return con


def samples(doc: Any) -> list[tuple[str, str, str, float]]:
    """The timed step_count samples in one export: (start, end, source, qty), times in UTC."""
    data = doc.get("data") if isinstance(doc, dict) else None
    metrics = data.get("metrics") if isinstance(data, dict) else None
    out = []
    for m in metrics if isinstance(metrics, list) else []:
        if not isinstance(m, dict) or m.get("name") != "step_count":
            continue
        for x in m.get("data") or []:
            try:
                start, end = _parse(x["start"]), _parse(x["end"])
                qty = float(x["qty"])
            except (KeyError, TypeError, ValueError):
                continue
            utc = datetime.timezone.utc
            out.append((start.astimezone(utc).isoformat(), end.astimezone(utc).isoformat(), str(x.get("source") or ""), qty))
    return out


def store(doc: Any, db: Path = DB) -> int:
    """Add an export's samples; returns how many it had."""
    rows = samples(doc)
    if rows:
        with _connect(db) as con:
            con.executemany("INSERT OR REPLACE INTO steps VALUES (?, ?, ?, ?)", rows)
    return len(rows)


def backfill(inbox: Path = INBOX, db: Path = DB) -> int:
    """Read every stored upload into the step db (once, when it doesn't exist yet)."""
    if db.exists():
        return 0
    n = 0
    for path in sorted(inbox.glob("*.json")):
        if path.name.endswith(".meta.json"):
            continue
        try:
            n += store(json.loads(path.read_bytes()), db)
        except ValueError:
            continue
    _connect(db).close()  # exists from now on, even with nothing in it
    return n


def _rows(day: datetime.date, db: Path) -> list[tuple[datetime.datetime, datetime.datetime, str, float]]:
    tz = datetime.datetime.now().astimezone().tzinfo
    lo = datetime.datetime.combine(day, datetime.time(), tz)
    hi = lo + datetime.timedelta(days=1)
    utc = datetime.timezone.utc
    with _connect(db) as con:
        rows = con.execute(
            "SELECT start, end, source, qty FROM steps WHERE end > ? AND start < ?",
            ((lo - datetime.timedelta(hours=1)).astimezone(utc).isoformat(), (hi + datetime.timedelta(hours=1)).astimezone(utc).isoformat()),
        ).fetchall()
    return [(_parse(s), _parse(e), src, q) for s, e, src, q in rows]


def _overlap(a: datetime.datetime, b: datetime.datetime, c: datetime.datetime, d: datetime.datetime) -> float:
    return max(0.0, (min(b, d) - max(a, c)).total_seconds())


def day_steps(day: datetime.date, exclude: Iterable[Window] = (), db: Path = DB) -> dict[str, int] | None:
    """{"steps", "removed"} for `day` (local), or None without any samples that
    day. `steps` leaves out what falls inside the `exclude` windows; `removed`
    is that part."""
    tz = datetime.datetime.now().astimezone().tzinfo
    lo = datetime.datetime.combine(day, datetime.time(), tz)
    hi = lo + datetime.timedelta(days=1)
    per_minute: dict[datetime.datetime, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for start, end, source, qty in _rows(day, db):
        span = max((end - start).total_seconds(), 1.0)
        minute = start.astimezone(tz).replace(second=0, microsecond=0)
        while minute < end:
            if lo <= minute < hi:
                part = _overlap(start, end, minute, minute + MINUTE) if end > start else span
                per_minute[minute][source] += qty * part / span
            minute += MINUTE
    if not per_minute:
        return None
    windows = list(exclude)
    total = removed = 0.0
    for minute, by_source in per_minute.items():
        steps = max(by_source.values())
        inside = min(60.0, sum(_overlap(minute, minute + MINUTE, a, b) for a, b in windows))
        total += steps
        removed += steps * inside / 60
    return {"steps": round(total - removed), "removed": round(removed)}


def run_windows(exercises: Iterable[dict[str, Any]]) -> list[Window]:
    """(start, end) of the runs among MFP exercise entries that have a start and minutes."""
    out = []
    for e in exercises:
        if not e.get("run") or not e.get("start") or not e.get("minutes"):
            continue
        try:
            start = _parse(e["start"])
        except ValueError:
            continue
        out.append((start, start + datetime.timedelta(minutes=e["minutes"])))
    return out
