"""Proposals: a change the coach suggests, applied once the user approves.

`changes` (JSON) holds any of:

    {"targets": {"base_kcal": 2300, "step_goal": 9000, ...},   # targets.TARGET_FIELDS
     "phase_start": {"kind": "cut", "start_date": "2027-01-04",
                     "goal_rate_kg_week": -0.5, "note": "..."},  # rate and note optional
     "phase_end": {"end_date": "2027-01-03"}}                    # end_date optional (today)

One proposal is open at a time: a new one supersedes the open one. Applying
claims the proposal first (open -> approved in one statement), so a double
tap or a repeated call applies nothing twice. Then the phase end, the phase
start and the targets go through targets.py, each logged in `changes` with
the proposal id; a change to base_kcal or the macros also sets the MFP goal
(mfp_goal.py, once per targets row).
"""

import datetime
import json
from typing import Any

from . import mfp_goal, targets
from .db import Database

GOAL_FIELDS = ("base_kcal", "protein_g_per_kg", "fat_g_per_kg")  # these change the MFP goal
SECTIONS = ("targets", "phase_start", "phase_end")


def validate(changes: Any) -> dict[str, Any]:
    """The changes checked and normalised; ValueError says what is wrong."""
    if not isinstance(changes, dict) or not changes:
        raise ValueError("changes must be a non-empty object with targets, phase_start and/or phase_end")
    unknown = set(changes) - set(SECTIONS)
    if unknown:
        raise ValueError(f"unknown change kinds: {', '.join(sorted(unknown))} (allowed: {', '.join(SECTIONS)})")
    out: dict[str, Any] = {}
    if "targets" in changes:
        out["targets"] = _targets(changes["targets"])
    if "phase_start" in changes:
        out["phase_start"] = _phase_start(changes["phase_start"])
    if "phase_end" in changes:
        out["phase_end"] = _phase_end(changes["phase_end"])
    return out


def _targets(values: Any) -> dict[str, Any]:
    if not isinstance(values, dict) or not values:
        raise ValueError("targets must be a non-empty object")
    unknown = set(values) - set(targets.TARGET_FIELDS)
    if unknown:
        raise ValueError(f"unknown target fields: {', '.join(sorted(unknown))} "
                         f"(allowed: {', '.join(targets.TARGET_FIELDS)})")
    for field, value in values.items():
        if not _number(value) or value < 0 or (value == 0 and field != "lifting_kcal"):
            raise ValueError(f"targets.{field} must be a positive number, not {value!r}")
    return dict(values)


def _phase_start(values: Any) -> dict[str, Any]:
    if not isinstance(values, dict):
        raise ValueError("phase_start must be an object")
    unknown = set(values) - {"kind", "start_date", "goal_rate_kg_week", "note"}
    if unknown:
        raise ValueError(f"unknown phase_start fields: {', '.join(sorted(unknown))}")
    if values.get("kind") not in targets.PHASE_KINDS:
        raise ValueError(f"phase_start.kind must be one of {', '.join(targets.PHASE_KINDS)}")
    rate = values.get("goal_rate_kg_week")
    if rate is not None and not _number(rate):
        raise ValueError("phase_start.goal_rate_kg_week must be a number (kg per week, negative to lose)")
    return {"kind": values["kind"], "start_date": _date(values.get("start_date"), "phase_start.start_date"),
            "goal_rate_kg_week": rate, "note": values.get("note")}


def _phase_end(values: Any) -> dict[str, Any]:
    if values is None:
        values = {}
    if not isinstance(values, dict) or set(values) - {"end_date"}:
        raise ValueError("phase_end must be an object with an optional end_date")
    end = values.get("end_date")
    return {"end_date": None if end is None else _date(end, "phase_end.end_date")}


def _number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _date(value: Any, name: str) -> str:
    try:
        return datetime.date.fromisoformat(value).isoformat()
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a date YYYY-MM-DD, not {value!r}") from None


def _at(now: datetime.datetime) -> str:
    return now.isoformat(timespec="seconds")


def get(db: Database, proposal_id: int) -> dict[str, Any] | None:
    row = db.one("SELECT * FROM proposals WHERE id = ?", (proposal_id,))
    if row is None:
        return None
    return {**dict(row), "changes": json.loads(row["changes"]),
            "calculation": json.loads(row["calculation"]) if row["calculation"] else None}


def create(db: Database, now: datetime.datetime, text: str, changes: Any, calculation: Any = None) -> int:
    """Store an open proposal (superseding the open one); returns its id."""
    if not text or not text.strip():
        raise ValueError("a proposal needs its text")
    changes = validate(changes)
    with db.transaction():
        db.execute("UPDATE proposals SET status = 'superseded', decided_at = ? WHERE status = 'open'", (_at(now),))
        return db.execute(
            "INSERT INTO proposals (text, changes, calculation, created_at) VALUES (?, ?, ?, ?)",
            (text.strip(), json.dumps(changes), None if calculation is None else json.dumps(calculation, default=str),
             _at(now))).lastrowid


async def apply(db: Database, api: Any, now: datetime.datetime, proposal_id: int,
                changes: Any = None, *, source: str = "user") -> str:
    """Apply an open proposal once (with `changes` instead of its own, when the
    user adjusted it). Returns what happened, in words for the user."""
    new = None if changes is None else validate(changes)
    claimed = db.execute(
        "UPDATE proposals SET status = 'approved', decided_at = ?, changes = coalesce(?, changes) "
        "WHERE id = ? AND status = 'open'",
        (_at(now), None if new is None else json.dumps(new), proposal_id)).rowcount
    if not claimed:
        status = db.value("SELECT status FROM proposals WHERE id = ?", (proposal_id,))
        if status is None:
            return f"There's no proposal {proposal_id}."
        return f"Proposal {proposal_id} is already {status}; nothing changed."

    p = get(db, proposal_id)
    todo, why = p["changes"], p["text"]
    kw = {"why": why, "source": source, "proposal_id": proposal_id}
    done: list[str] = []
    try:
        if "phase_end" in todo:
            ended = targets.end_phase(db, now, todo["phase_end"]["end_date"], **kw)
            done.append(f"{ended['kind']} phase ended on {ended['end_date']}" if ended else "no phase was running")
        if "phase_start" in todo:
            s = todo["phase_start"]
            targets.set_phase(db, now, s["kind"], s["start_date"], s["goal_rate_kg_week"], s["note"], **kw)
            done.append(f"{s['kind']} phase from {s['start_date']}")
        if "targets" in todo:
            before = targets.targets_on(db, now.date()) or {}
            targets.set_targets(db, now, todo["targets"], **kw)
            done += [f"{f} {_num(before.get(f))} → {_num(v)}" for f, v in todo["targets"].items()]
    except ValueError as exc:
        if done:  # partly applied: keep it approved, say what went in
            return f"Proposal {proposal_id} only partly applied ({'; '.join(done)}): {exc}"
        db.execute("UPDATE proposals SET status = 'open', decided_at = NULL WHERE id = ?", (proposal_id,))
        raise ValueError(f"proposal {proposal_id} can't be applied, it stays open: {exc}") from exc

    lines = [f"✅ Applied proposal {proposal_id}: {'; '.join(done)}."]
    if "targets" in todo and set(todo["targets"]) & set(GOAL_FIELDS):
        lines.append(await _mfp(db, api, now, **kw))
    return "\n".join(lines)


async def _mfp(db: Database, api: Any, now: datetime.datetime, **kw: Any) -> str:
    if targets.base_goal(db, now.date()) is None:
        return "⚠️ MyFitnessPal goal not set: there's no weigh-in to work out the macros from."
    result = await mfp_goal.set_base_goal(db, api, now, **kw)
    if result is None:
        return "MyFitnessPal goal: already written for these targets, not sent again."
    return mfp_goal.describe(result)


def _num(value: Any) -> str:
    if value is None:
        return "(none)"
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return f"{value:,}" if isinstance(value, int) else str(value)


def decline(db: Database, now: datetime.datetime, proposal_id: int, why: str | None = None) -> str:
    """Mark an open proposal declined (the reason goes into `changes`)."""
    with db.transaction():
        claimed = db.execute("UPDATE proposals SET status = 'declined', decided_at = ? WHERE id = ? AND status = 'open'",
                             (_at(now), proposal_id)).rowcount
        if claimed:
            db.execute("INSERT INTO changes (at, what, before, after, why, source, proposal_id) "
                       "VALUES (?, 'proposal', '\"open\"', '\"declined\"', ?, 'user', ?)", (_at(now), why, proposal_id))
    if claimed:
        return f"Proposal {proposal_id} declined."
    status = db.value("SELECT status FROM proposals WHERE id = ?", (proposal_id,))
    return f"There's no proposal {proposal_id}." if status is None else f"Proposal {proposal_id} is already {status}."
