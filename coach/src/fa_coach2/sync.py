"""Sync history from the api into the coach db: MFP food totals, weight,
steps (Apple Health's, runs left out, when the export has the day) and
exercises; Hevy sessions with their exercises and sets.

- The first sync loads `HISTORY_DAYS` (16 weeks up to today). Later syncs
  fetch from where the last one ended and always re-read the last
  `RECHECK_DAYS`, so late edits land. Hevy is re-read over the whole
  `HISTORY_DAYS` once every `HEVY_FULL_READ_DAYS`, so a session logged long
  after its date still lands.
- MFP is read in `MFP_CHUNK_DAYS` chunks; each chunk is stored (and
  `synced_through` moved) on its own. A day the api couldn't read is skipped
  and named in `last_error` of a successful run; a chunk where no day could be
  read fails the run.
- Each source records its last attempt and success in `sync_state`; alerts.py
  reads it. A failing source never stops the other.
- Weigh-ins far from their neighbours are marked `outlier`, silently.
"""

import asyncio
import datetime
import logging
import statistics
from typing import Any

from .db import Database

HISTORY_DAYS = 16 * 7
RECHECK_DAYS = 7
QUICK_RECHECK_DAYS = 1  # the web page's fast Refresh: today (a full sync of the week follows)
HEVY_FULL_READ_DAYS = 7  # days between full re-reads of the Hevy history
MFP_CHUNK_DAYS = 28  # days per api request (the api reads MFP day by day)
OUTLIER_KG = 3.0  # only clear typos: the scale records every weigh-in, spikes are real
OUTLIER_WINDOW_DAYS = 3  # neighbours: other weigh-ins within this many days either side (at least two)

Date = datetime.date
logger = logging.getLogger("fa-coach2.sync")


async def sync(db: Database, api, now: datetime.datetime, recheck_days: int = RECHECK_DAYS,
               fast: bool = False) -> None:
    """Sync MFP and Hevy at the same time; a failure is stored in `sync_state`
    and logged, the other still runs. `recheck_days`: how many recent days are
    read again (gaps are always filled). `fast`: MFP totals without the diary
    page (the web page's Refresh; a full sync follows and corrects them).
    Safe to run concurrently: every db write happens between awaits."""
    async def one(name: str, run) -> None:
        try:
            await run
        except Exception:
            logger.exception("sync %s failed", name)

    await asyncio.gather(one("mfp", sync_mfp(db, api, now, recheck_days, fast)),
                         one("hevy", sync_hevy(db, api, now, recheck_days)))


async def sync_mfp(db: Database, api, now: datetime.datetime, recheck_days: int = RECHECK_DAYS,
                   fast: bool = False) -> None:
    async with _Run(db, "mfp", now, recheck_days=recheck_days) as run:
        # Fast only for the recent days themselves: a gap (or a first sync) is read exactly,
        # since the follow-up full sync re-reads only the recent week.
        fast = fast and run.start >= now.date() - datetime.timedelta(days=recheck_days - 1)
        failed: list[str] = []
        start = run.start
        while start <= run.end:
            end = min(start + datetime.timedelta(days=MFP_CHUNK_DAYS - 1), run.end)
            records = await api.mfp_days(start, end, fast=fast) if fast else await api.mfp_days(start, end)
            good = [r for r in records if not r.get("error")]
            if records and not good:
                raise NoDayRead(f"MFP couldn't read any day from {start} to {end}")
            failed += [r["date"] for r in records if r.get("error")]
            with db.transaction():
                for record in good:
                    _store_day(db, record, now, fast)
                _set(db, "mfp", synced_through=end.isoformat())
            run.count += len(good)
            start = end + datetime.timedelta(days=1)
        _mark_outliers(db)
        if failed:
            run.warning = f"MFP couldn't read {', '.join(failed)}"


async def sync_hevy(db: Database, api, now: datetime.datetime, recheck_days: int = RECHECK_DAYS) -> None:
    async with _Run(db, "hevy", now, full_read_days=HEVY_FULL_READ_DAYS, recheck_days=recheck_days) as run:
        sessions = await api.hevy_sessions(run.start, run.end)
        known = {r[0] for r in db.all("SELECT id FROM lift_sessions WHERE date BETWEEN ? AND ?",
                                      (run.start.isoformat(), run.end.isoformat()))}
        with db.transaction():
            for gone in known - {s["id"] for s in sessions}:  # deleted in Hevy
                db.execute("DELETE FROM lift_sessions WHERE id = ?", (gone,))
            for s in sessions:
                _store_session(db, s, now)
            _set(db, "hevy", synced_through=run.end.isoformat())
        run.count = len(sessions)
        run.new = len({s["id"] for s in sessions} - known)


class NoDayRead(RuntimeError):
    """Every day of a chunk failed."""


class _Run:
    """One source's sync: works out the range and records the outcome in `sync_state`."""

    def __init__(self, db: Database, source: str, now: datetime.datetime, full_read_days: int | None = None,
                 recheck_days: int = RECHECK_DAYS):
        self.db, self.source, self.now = db, source, now
        today = now.date()
        row = db.one("SELECT synced_through, full_read_on FROM sync_state WHERE source = ?", (source,))
        through, full_read_on = (row[0], row[1]) if row else (None, None)
        first = today - datetime.timedelta(days=HISTORY_DAYS - 1)
        full_read_due = full_read_days is not None and (
            full_read_on is None or (today - Date.fromisoformat(full_read_on)).days >= full_read_days)
        if through is None or full_read_due:
            self.start = first
        else:
            resume = Date.fromisoformat(through) + datetime.timedelta(days=1)
            recheck = today - datetime.timedelta(days=recheck_days - 1)
            self.start = max(first, min(resume, recheck))
        self.end = today
        self.full_read = self.start == first
        self.count = 0
        self.new: int | None = None
        self.warning: str | None = None

    async def __aenter__(self) -> "_Run":
        self.db.execute("INSERT OR IGNORE INTO sync_state (source) VALUES (?)", (self.source,))
        _set(self.db, self.source, last_attempt_at=self.now.isoformat())
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        if exc is not None:
            # Never the exception's text (it could quote headers), only its class.
            error = str(exc) if isinstance(exc, NoDayRead) else f"the sync failed ({type(exc).__name__})"
            _set(self.db, self.source, last_error=error, last_count=None, last_new=None)
            return  # re-raised; sync() logs it
        _set(self.db, self.source, last_success_at=self.now.isoformat(), last_error=self.warning,
             last_start=self.start.isoformat(), last_end=self.end.isoformat(), last_count=self.count,
             last_new=self.new)
        if self.full_read:
            _set(self.db, self.source, full_read_on=self.end.isoformat())


def _set(db: Database, source: str, **values: Any) -> None:
    columns = ", ".join(f"{k} = ?" for k in values)
    db.execute(f"UPDATE sync_state SET {columns} WHERE source = ?", (*values.values(), source))


# --- storing -----------------------------------------------------------------


def _store_day(db: Database, record: dict[str, Any], now: datetime.datetime, fast: bool = False) -> None:
    day = record["date"]
    food = record.get("food") or {}
    if fast:  # no `complete` and entries per meal: keep the stored ones until a full sync
        old = db.one("SELECT complete, food_entries FROM mfp_days WHERE date = ?", (day,))
        entries = int(food.get("entries") or 0)
        food = {**food, "complete": bool(old["complete"]) if old else False,
                "entries": max(old["food_entries"], entries) if old and entries else entries}
    db.execute(
        "INSERT OR REPLACE INTO mfp_days (date, kcal, protein_g, carbs_g, fat_g, fiber_g, produce_g, complete,"
        " food_entries, steps, run_steps_removed, synced_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (day, food.get("kcal"), food.get("protein_g"), food.get("carbs_g"), food.get("fat_g"), food.get("fiber_g"),
         food.get("produce_g"), int(bool(food.get("complete"))), int(food.get("entries") or 0), record.get("steps"),
         int(record.get("run_steps_removed") or 0), now.isoformat()),
    )
    db.execute("DELETE FROM mfp_exercises WHERE date = ?", (day,))
    for i, e in enumerate(record.get("exercises") or []):
        db.execute(
            "INSERT INTO mfp_exercises (date, position, name, source, is_run, kcal, distance_km, minutes, start_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (day, i, e.get("name"), e.get("source"), int(bool(e.get("run"))), e.get("kcal"), e.get("distance_km"),
             e.get("minutes"), e.get("start")),
        )
    weight = record.get("weight_kg")
    if weight is None:
        db.execute("DELETE FROM weigh_ins WHERE date = ?", (day,))
    else:
        db.execute(
            "INSERT INTO weigh_ins (date, weight_kg, synced_at) VALUES (?, ?, ?)"
            " ON CONFLICT (date) DO UPDATE SET weight_kg = excluded.weight_kg, synced_at = excluded.synced_at",
            (day, float(weight), now.isoformat()),
        )


def _store_session(db: Database, s: dict[str, Any], now: datetime.datetime) -> None:
    db.execute(
        "INSERT INTO lift_sessions (id, date, name, start_at, end_at, minutes, first_seen_at, synced_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (id) DO UPDATE SET date = excluded.date, name = excluded.name,"
        " start_at = excluded.start_at, end_at = excluded.end_at, minutes = excluded.minutes,"
        " synced_at = excluded.synced_at",
        (s["id"], s["date"], s.get("name"), s.get("start"), s.get("end"), s.get("minutes"), now.isoformat(),
         now.isoformat()),
    )
    db.execute("DELETE FROM lift_exercises WHERE session_id = ?", (s["id"],))
    db.execute("DELETE FROM lift_sets WHERE session_id = ?", (s["id"],))
    for i, e in enumerate(s.get("exercises") or []):
        db.execute(
            "INSERT INTO lift_exercises (session_id, position, exercise_id, title, exercise_type) VALUES (?, ?, ?, ?, ?)",
            (s["id"], i, e.get("exercise_id"), e.get("title"), e.get("exercise_type")),
        )
        for j, x in enumerate(e.get("sets") or []):
            db.execute(
                "INSERT INTO lift_sets (session_id, exercise_position, position, type, weight_kg, reps, distance_m,"
                " duration_s, rpe) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (s["id"], i, j, x.get("type"), x.get("weight_kg"), x.get("reps"), x.get("distance_m"),
                 x.get("duration_s"), x.get("rpe")),
            )


def _mark_outliers(db: Database) -> None:
    """A weigh-in more than OUTLIER_KG from the median of the other weigh-ins
    within OUTLIER_WINDOW_DAYS either side (at least two) is an outlier.
    Recomputed over all weigh-ins, so a flag can change as neighbours arrive."""
    weights = [(Date.fromisoformat(r[0]), r[1]) for r in db.all("SELECT date, weight_kg FROM weigh_ins ORDER BY date")]
    with db.transaction():
        for day, kg in weights:
            neighbours = [w for d, w in weights if d != day and abs((d - day).days) <= OUTLIER_WINDOW_DAYS]
            outlier = len(neighbours) >= 2 and abs(kg - statistics.median(neighbours)) > OUTLIER_KG
            db.execute("UPDATE weigh_ins SET outlier = ? WHERE date = ?", (int(outlier), day.isoformat()))
