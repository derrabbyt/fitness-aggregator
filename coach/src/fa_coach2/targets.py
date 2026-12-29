"""The daily target and the stored numbers behind it (targets, phases).

The only coaching maths in code:

    day target = base_kcal                          (a rest day at the step goal)
               + k x (steps - step_goal)            (above and below the goal)
               + lifting_kcal x Hevy sessions
               + Strava run kcal as reported        (mfp_exercises.is_run)
               + reported activities' kcal
    k          = kcal_per_step_at_70kg x weight / 70
    macros     = protein and fat g/kg x weight, carbs the rest of the kcal

`weight` is the trend weight on that day: the mean of the non-outlier
weigh-ins in the 7 days ending that day, else the latest one before.
Targets are versioned (`valid_from`): a day uses the newest row with
valid_from <= day, so past days keep the numbers in force then. Every change
goes through `set_targets` / `set_phase` / `end_phase` and lands in `changes`.
"""

import datetime
import json
from typing import Any

from .db import Database

Date = datetime.date
DAY = datetime.timedelta(days=1)

TREND_DAYS = 7
REFERENCE_KG = 70  # kcal_per_step_at_70kg is per step at this weight
TARGET_FIELDS = ("base_kcal", "protein_g_per_kg", "fat_g_per_kg", "step_goal", "lifting_kcal",
                 "kcal_per_step_at_70kg")
REQUIRED_FIELDS = ("base_kcal", "protein_g_per_kg", "fat_g_per_kg")  # the rest have schema defaults
PHASE_KINDS = ("cut", "reverse_bulk", "bulk", "maintenance")


def _iso(day: Date | str) -> str:
    return day if isinstance(day, str) else day.isoformat()


# --- reading ---------------------------------------------------------------------


def targets_on(db: Database, day: Date | str) -> dict[str, Any] | None:
    """The targets row in force on `day`, None before the first one."""
    row = db.one("SELECT * FROM targets WHERE valid_from <= ? ORDER BY valid_from DESC, id DESC LIMIT 1",
                 (_iso(day),))
    return dict(row) if row else None


def phase_on(db: Database, day: Date | str) -> dict[str, Any] | None:
    """The phase covering `day` (start_date <= day <= end_date, or still running)."""
    row = db.one("SELECT * FROM phases WHERE start_date <= :d AND (end_date IS NULL OR end_date >= :d) "
                 "ORDER BY start_date DESC, id DESC LIMIT 1", {"d": _iso(day)})
    return dict(row) if row else None


def current(db: Database, day: Date | str) -> dict[str, Any]:
    """{targets, phase} in force on `day` (either may be None)."""
    return {"targets": targets_on(db, day), "phase": phase_on(db, day)}


def trend_weight(db: Database, day: Date | str) -> float | None:
    """Mean of the non-outlier weigh-ins in the 7 days ending `day`; else the
    latest non-outlier weigh-in before them; None without any."""
    end = Date.fromisoformat(_iso(day))
    start = end - (TREND_DAYS - 1) * DAY
    mean = db.value("SELECT avg(weight_kg) FROM weigh_ins WHERE outlier = 0 AND date BETWEEN ? AND ?",
                    (start.isoformat(), end.isoformat()))
    if mean is None:
        mean = db.value("SELECT weight_kg FROM weigh_ins WHERE outlier = 0 AND date < ? ORDER BY date DESC LIMIT 1",
                        (start.isoformat(),))
    return round(mean, 2) if mean is not None else None


def macros(t: dict[str, Any], kcal: float, weight_kg: float | None) -> dict[str, Any] | None:
    """Protein and fat at g/kg of `weight_kg`, carbs the rest of `kcal` (grams rounded)."""
    if weight_kg is None:
        return None
    protein = t["protein_g_per_kg"] * weight_kg
    fat = t["fat_g_per_kg"] * weight_kg
    carbs = (kcal - 4 * protein - 9 * fat) / 4
    return {"protein_g": round(protein), "fat_g": round(fat), "carbs_g": round(carbs),
            "protein_g_per_kg": t["protein_g_per_kg"], "fat_g_per_kg": t["fat_g_per_kg"], "weight_kg": weight_kg}


def day_target(db: Database, day: Date | str) -> dict[str, Any] | None:
    """`day`'s target and its parts, from the numbers in force that day; None
    before the first targets row. A day without a step count gets no step part
    (0) and the flag "no_steps"; no weigh-in at all: k at 70 kg, no macros,
    flag "no_weight". Each part is rounded to whole kcal; total = their sum."""
    d = _iso(day)
    t = targets_on(db, d)
    if t is None:
        return None
    flags: list[str] = []

    weight = trend_weight(db, d)
    if weight is None:
        flags.append("no_weight")
    k = t["kcal_per_step_at_70kg"] * (weight or REFERENCE_KG) / REFERENCE_KG
    steps = db.value("SELECT steps FROM mfp_days WHERE date = ?", (d,))
    if steps is None:
        flags.append("no_steps")
        step_kcal = 0
    else:
        step_kcal = round(k * (steps - t["step_goal"]))

    sessions = db.value("SELECT count(*) FROM lift_sessions WHERE date = ?", (d,))
    lifting_kcal = round(t["lifting_kcal"] * sessions)
    runs = [{"name": r["name"], "kcal": round(r["kcal"] or 0)} for r in db.all(
        "SELECT name, kcal FROM mfp_exercises WHERE date = ? AND is_run = 1 ORDER BY position", (d,))]
    activities = [{"name": r["name"], "kcal": round(r["kcal"])} for r in db.all(
        "SELECT name, kcal FROM activities WHERE date = ? ORDER BY id", (d,))]

    base = round(t["base_kcal"])
    runs_kcal = sum(r["kcal"] for r in runs)
    activities_kcal = sum(a["kcal"] for a in activities)
    total = base + step_kcal + lifting_kcal + runs_kcal + activities_kcal
    return {
        "date": d,
        "targets_id": t["id"],
        "weight_kg": weight,
        "base_kcal": base,
        "steps": {"steps": steps, "goal": t["step_goal"], "k": round(k, 4), "kcal": step_kcal},
        "lifting": {"sessions": sessions, "kcal_each": t["lifting_kcal"], "kcal": lifting_kcal},
        "runs": {"items": runs, "kcal": runs_kcal},
        "activities": {"items": activities, "kcal": activities_kcal},
        "total_kcal": total,
        "macros": macros(t, total, weight),
        "flags": flags,
    }


def base_goal(db: Database, day: Date | str) -> dict[str, Any] | None:
    """The MFP goal: a rest day at the step goal (base_kcal) with its macros
    at `day`'s trend weight. None without targets or any weigh-in."""
    t = targets_on(db, day)
    m = macros(t, t["base_kcal"], trend_weight(db, day)) if t else None
    if m is None:
        return None
    return {"kcal": round(t["base_kcal"]), "protein_g": m["protein_g"], "carbs_g": m["carbs_g"], "fat_g": m["fat_g"]}


# --- changing ---------------------------------------------------------------------


def _log(db: Database, at: str, what: str, before: Any, after: Any, why: str, source: str,
         proposal_id: int | None) -> None:
    db.execute("INSERT INTO changes (at, what, before, after, why, source, proposal_id) VALUES (?, ?, ?, ?, ?, ?, ?)",
               (at, what, None if before is None else json.dumps(before),
                None if after is None else json.dumps(after), why, source, proposal_id))


def set_targets(db: Database, now: datetime.datetime, changes: dict[str, Any], *, why: str, source: str,
                proposal_id: int | None = None) -> dict[str, Any]:
    """Add a targets row valid from today: `changes` on top of the row in force
    today (unchanged fields carried over), one `changes` row per changed
    field. Nothing changed: no new row. Returns the row in force today."""
    unknown = set(changes) - set(TARGET_FIELDS)
    if unknown:
        raise ValueError(f"unknown target fields: {', '.join(sorted(unknown))}")
    today, at = now.date().isoformat(), now.isoformat(timespec="seconds")
    with db.transaction():
        old = targets_on(db, today)
        if old is None:
            missing = [f for f in REQUIRED_FIELDS if f not in changes]
            if missing:
                raise ValueError(f"the first targets need {', '.join(missing)}")
        changed = {f: v for f, v in changes.items() if old is None or old[f] != v}
        if not changed:
            return old
        values = {f: old[f] for f in TARGET_FIELDS} if old else {}
        values.update(changed)
        cols = ", ".join(values)
        db.execute(f"INSERT INTO targets (valid_from, {cols}, created_at) "
                   f"VALUES (?, {', '.join('?' * len(values))}, ?)", (today, *values.values(), at))
        for field, value in changed.items():
            _log(db, at, f"targets.{field}", old[field] if old else None, value, why, source, proposal_id)
        return targets_on(db, today)


def set_phase(db: Database, now: datetime.datetime, kind: str, start_date: Date | str,
              goal_rate_kg_week: float | None = None, note: str | None = None, *, why: str, source: str,
              proposal_id: int | None = None) -> dict[str, Any]:
    """Start a phase on `start_date`; the running one ends the day before."""
    if kind not in PHASE_KINDS:
        raise ValueError(f"unknown phase kind {kind!r}")
    start = Date.fromisoformat(_iso(start_date))
    at = now.isoformat(timespec="seconds")
    with db.transaction():
        running = _running(db)
        if running is not None:
            if running["start_date"] >= start.isoformat():
                raise ValueError(f"the running phase starts {running['start_date']}, not before {start}")
            _end(db, running, (start - DAY).isoformat(), at, why, source, proposal_id)
        new_id = db.execute(
            "INSERT INTO phases (kind, start_date, goal_rate_kg_week, note, created_at) VALUES (?, ?, ?, ?, ?)",
            (kind, start.isoformat(), goal_rate_kg_week, note, at)).lastrowid
        new = dict(db.one("SELECT * FROM phases WHERE id = ?", (new_id,)))
        _log(db, at, "phase.start", None, _public(new), why, source, proposal_id)
        return new


def end_phase(db: Database, now: datetime.datetime, end_date: Date | str | None = None, *, why: str, source: str,
              proposal_id: int | None = None) -> dict[str, Any] | None:
    """End the running phase on `end_date` (its last day; default today).
    None if no phase runs."""
    end = _iso(end_date) if end_date is not None else now.date().isoformat()
    with db.transaction():
        running = _running(db)
        if running is None:
            return None
        if end < running["start_date"]:
            raise ValueError(f"the running phase starts {running['start_date']}, after {end}")
        return _end(db, running, end, now.isoformat(timespec="seconds"), why, source, proposal_id)


def _running(db: Database) -> dict[str, Any] | None:
    row = db.one("SELECT * FROM phases WHERE end_date IS NULL")
    return dict(row) if row else None


def _end(db: Database, phase: dict[str, Any], end: str, at: str, why: str, source: str,
         proposal_id: int | None) -> dict[str, Any]:
    db.execute("UPDATE phases SET end_date = ? WHERE id = ?", (end, phase["id"]))
    _log(db, at, "phase.end", _public(phase), {**_public(phase), "end_date": end}, why, source, proposal_id)
    return {**phase, "end_date": end}


def _public(phase: dict[str, Any]) -> dict[str, Any]:
    return {k: phase[k] for k in ("id", "kind", "start_date", "end_date", "goal_rate_kg_week", "note")}
