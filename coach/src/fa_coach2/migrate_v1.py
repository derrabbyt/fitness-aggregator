"""One-off copy of what stays from the v1 coach.db into a v2 database.

Synced history, profile, sync state, context notes (as notes), phases and
their targets, waist / body fat / photo metadata, and the training plan as
plain text. The old db is opened read-only. Runs once: a second call finds
the 'migration' row in `changes` and does nothing.

    python -m fa_coach2.migrate_v1 state/coach/coach.db state/coach/coach2.db
"""

import datetime
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any

from .db import Database

SYNCED = ("mfp_days", "mfp_exercises", "weigh_ins", "lift_sessions", "lift_exercises", "lift_sets", "sync_state")
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
# v1's per-phase params (coach-skills/skills/phase-*/params.yaml), used where a phase's setup has no value.
PROTEIN_G_PER_KG = {"cut": 2.5}
DEFAULT_FAT_G_PER_KG = {"cut": 0.6}
STEP_GOAL = 10000
# Facts about the data so far, added as notes once (they belong to the user's
# data, not the general guidelines; the user or the coach can edit or delete them).
DATA_NOTES = (
    "Christmas 2026 (about Dec 20 - Jan 1): irregular eating and logging; treat those weeks as unreliable.",
    "Steps come from the Apple Health export (deduped, steps during runs left out) from Dec 1 2026 on, "
    "before that from MFP. Mid-December MFP badly undercounted (it read the old phone during a phone "
    "switch); the stored December steps are the Apple Health ones and are fine.",
)


def migrate_from_v1(old_db_path: Path | str, new_db_path: Path | str,
                    now: datetime.datetime | None = None) -> dict[str, int]:
    """Copy v1 data into the v2 db at `new_db_path` (created if missing).
    Returns the rows copied per v2 table; {} if it already ran."""
    now = now or datetime.datetime.now().astimezone()
    old = sqlite3.connect(f"file:{Path(old_db_path).resolve()}?mode=ro", uri=True)
    old.row_factory = sqlite3.Row
    new = Database(new_db_path)
    try:
        if new.value("SELECT 1 FROM changes WHERE source = 'migration'"):
            return {}
        at = now.isoformat(timespec="seconds")
        with new.transaction():
            counts = {table: _copy(old, new, table) for table in SYNCED}
            if "run_steps_removed" not in _columns(old, "mfp_days"):
                # v1 before its health-steps migration: re-read MFP in full, as that migration does.
                new.execute("UPDATE sync_state SET synced_through = NULL WHERE source = 'mfp'")
            counts["profile"] = _copy(old, new, "profile")
            counts["notes"] = _notes(old, new)
            for text in DATA_NOTES:
                new.execute("INSERT INTO notes (text, created_at, updated_at) VALUES (?, ?, ?)", (text, at, at))
            counts["notes"] += len(DATA_NOTES)
            counts["training_plan"] = _training_plan(old, new, at)
            counts["phases"], counts["targets"] = _phases_and_targets(old, new)
            counts["activities"] = _activities(old, new)
            counts["measurements"] = _measurements(old, new)
            counts["photos"] = _photos(old, new)
            new.execute("INSERT INTO changes (at, what, after, why, source) VALUES (?, 'migration', ?, ?, 'migration')",
                        (at, json.dumps(counts), f"copied from {Path(old_db_path).name}"))
        return counts
    finally:
        old.close()
        new.close()


def _tables(old: sqlite3.Connection) -> set[str]:
    return {r[0] for r in old.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def _columns(conn: sqlite3.Connection, table: str) -> list[str]:
    return [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]


def _rows(old: sqlite3.Connection, sql: str, table: str, params: tuple = ()) -> list[sqlite3.Row]:
    return old.execute(sql, params).fetchall() if table in _tables(old) else []


def _copy(old: sqlite3.Connection, new: Database, table: str) -> int:
    """Copy the columns both tables have, row for row."""
    if table not in _tables(old):
        return 0
    cols = [c for c in _columns(new.conn, table) if c in _columns(old, table)]
    names = ", ".join(cols)
    rows = old.execute(f"SELECT {names} FROM {table}").fetchall()
    new.conn.executemany(f"INSERT OR REPLACE INTO {table} ({names}) VALUES ({', '.join('?' * len(cols))})",
                         [tuple(r) for r in rows])
    return len(rows)


def _notes(old: sqlite3.Connection, new: Database) -> int:
    """Context notes become plain notes with their dates in front; repeats are dropped."""
    seen, n = set(), 0
    for r in _rows(old, "SELECT * FROM context_notes ORDER BY created_at, id", "context_notes"):
        if r["text"] in seen:
            continue
        seen.add(r["text"])
        start, end = r["applies_from"], r["applies_to"]
        when = start if end == start else f"{start} to {end}" if end else f"from {start}"
        new.execute("INSERT INTO notes (text, created_at, updated_at) VALUES (?, ?, ?)",
                    (f"{when}: {r['text']}", r["created_at"], r["created_at"]))
        n += 1
    return n


def plan_text(plan: dict[str, Any]) -> str:
    """v1's plan JSON as one line per weekday, e.g. "Mon: Pull 06:30; Easy run (optional)"."""
    lines = []
    for day in WEEKDAYS:
        items = []
        for s in plan.get("days", {}).get(day) or []:
            time, extra = s.get("time"), []
            text = s["name"]
            if time and time[:2].isdigit():
                text += f" {time}"
            elif time:
                extra.append(time)
            if s.get("optional"):
                extra.append("optional")
            items.append(text + (f" ({', '.join(extra)})" if extra else ""))
        lines.append(f"{day[:3].title()}: {'; '.join(items) or 'rest'}")
    return "\n".join(lines)


def _training_plan(old: sqlite3.Connection, new: Database, at: str) -> int:
    rows = _rows(old, "SELECT plan FROM training_plan ORDER BY valid_from DESC, id DESC LIMIT 1", "training_plan")
    if not rows:
        return 0
    new.execute("INSERT INTO training_plan (text, created_at) VALUES (?, ?)", (plan_text(json.loads(rows[0]["plan"])), at))
    return 1


def _setup_on(old: sqlite3.Connection, phase: sqlite3.Row, day: str) -> dict[str, Any]:
    """A v1 phase's setup values in force on `day` (its setup, then setup_changes up to that day)."""
    setup = json.loads(phase["setup"])
    for r in _rows(old, "SELECT key, value, valid_from FROM setup_changes WHERE phase_row_id = ?"
                        " ORDER BY valid_from, id", "setup_changes", (phase["id"],)):
        if r["valid_from"] <= day:
            setup[r["key"]] = json.loads(r["value"])
    return setup


def _phase_note(kind: str, s: dict[str, Any]) -> str:
    parts = []
    if kind == "cut" and s.get("deficit_kcal") is not None:
        parts.append(f"{s.get('cut_level') or ''} cut, -{s['deficit_kcal']} kcal/day".strip())
    if s.get("week1_increase_kcal"):
        parts.append(f"+{s['week1_increase_kcal']} kcal in week 1")
    if s.get("starting_calories_kcal"):
        parts.append(f"started from {s['starting_calories_kcal']} kcal/day")
    if s.get("starting_trend_weight_kg"):
        parts.append(f"trend weight at start {s['starting_trend_weight_kg']} kg")
    if s.get("end_date"):
        parts.append(f"planned end {s['end_date']}")
    return "; ".join(parts) or None


def _phases_and_targets(old: sqlite3.Connection, new: Database) -> tuple[int, int]:
    """Every v1 phase that covered a day, and each of its targets rows (the last
    one per valid_from), with base_kcal = v1's base at the step goal + surplus."""
    phases = targets = 0
    for p in _rows(old, "SELECT * FROM phases ORDER BY start_date, started_at", "phases"):
        end = p["end_date"] if p["status"] == "ended" else None
        if p["status"] == "ended" and (end is None or end < p["start_date"]):
            continue  # erased (replaced on its start day)
        setup = _setup_on(old, p, p["start_date"])
        new.execute("INSERT INTO phases (kind, start_date, end_date, note, created_at) VALUES (?, ?, ?, ?, ?)",
                    (p["phase_id"], p["start_date"], end, _phase_note(p["phase_id"], setup), p["started_at"]))
        phases += 1
        rows = _rows(old, "SELECT * FROM targets WHERE phase_row_id = ? ORDER BY valid_from, id", "targets", (p["id"],))
        last = {r["valid_from"]: r for r in rows}  # the last row per valid_from wins, as in v1
        for day, r in last.items():
            s = _setup_on(old, p, day)
            goal = s.get("step_goal") or STEP_GOAL
            k, avg = r["step_kcal_per_step"], r["avg_day_steps"]
            base_at_goal = r["base_maintenance_kcal"] - (k * (avg - goal) if k is not None and avg is not None else 0)
            new.execute(
                "INSERT INTO targets (valid_from, base_kcal, protein_g_per_kg, fat_g_per_kg, step_goal, lifting_kcal,"
                " created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (day, round(base_at_goal + r["surplus_kcal"]), PROTEIN_G_PER_KG.get(p["phase_id"], 2.0),
                 s.get("fat_g_per_kg_start") or DEFAULT_FAT_G_PER_KG.get(p["phase_id"], 0.8), goal,
                 s.get("lifting_kcal_per_session") or 250, r["created_at"]))
            targets += 1
    return phases, targets


def _activities(old: sqlite3.Connection, new: Database) -> int:
    """Reported sessions with their own kcal (v1's extras and done sessions)."""
    rows = _rows(old, "SELECT * FROM session_statuses WHERE status != 'skipped' AND kcal IS NOT NULL ORDER BY date",
                 "session_statuses")
    for r in rows:
        new.execute("INSERT INTO activities (date, name, kcal, created_at) VALUES (?, ?, ?, ?)",
                    (r["date"], r["name"] or r["activity"] or r["type"], r["kcal"], r["created_at"]))
    return len(rows)


def _measurements(old: sqlite3.Connection, new: Database) -> int:
    rows = [(r["date"], "waist_cm", r["cm"], "user", r["created_at"])
            for r in _rows(old, "SELECT * FROM waist_measurements ORDER BY date, id", "waist_measurements")]
    rows += [(r["date"], "body_fat_pct", r["pct"], "user" if r["source"] == "user" else "estimate", r["created_at"])
             for r in _rows(old, "SELECT * FROM body_fat_estimates ORDER BY date, id", "body_fat_estimates")]
    new.conn.executemany("INSERT INTO measurements (date, kind, value, source, created_at) VALUES (?, ?, ?, ?, ?)", rows)
    return len(rows)


def _photos(old: sqlite3.Connection, new: Database) -> int:
    rows = _rows(old, "SELECT * FROM photos ORDER BY set_date, id", "photos")
    new.conn.executemany("INSERT OR IGNORE INTO photos (date, path, caption, received_at) VALUES (?, ?, ?, ?)",
                         [(r["set_date"], r["path"], r["caption"], r["received_at"]) for r in rows])
    return len(rows)


if __name__ == "__main__":
    print(json.dumps(migrate_from_v1(sys.argv[1], sys.argv[2]), indent=1))
