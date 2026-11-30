"""Phases, their setup values and targets (tables from migrations/05_phases.sql).
Every number here is computed by code; the model only sees the results.

Read API for features:
- `end_active(coach, at, end_date)`: ends the active phase (ending it from
  Telegram, or a new phase start).
- `active(coach)`: the active phase {id, phase_id, status, start_date,
  end_date, setup, first_change_applied, started_at, ended_at} or None
  (nothing is active before the user confirms a phase start, or after it ended).
- `get(coach, phase_row_id)`: one phase by its row id, or None.
- `on(coach, day)`: the phase whose span covers `day` (active or ended), or
  None. A span is start_date..end_date; the active phase has no end_date and
  covers every day from its start. An ended phase's last day is the day
  before it was ended (features/phase_end.py, or a new phase start).
- `params(coach)`: coach-core params merged with the active phase's params
  and its setup values (run discount, wrestling/lifting kcal, fat start,
  photos, time goal, logistics -> `messaging` and `activity.soft_floor_min_days`;
  a cut's `deficit_kcal` -> its start deficit and band, `cut.apply`).
  This is the `params` block facts carry. Today's values.
- `params_on(coach, day)`: the same for `day`: the params of the phase of
  that day (`on`) with the setup values in force that day (`setup_on`; core
  params alone outside a phase). Every computation for a specific day uses
  it, so a later change never rewrites a past day.
- Setup history (migrations/23_setup_history.sql): `record_setup_change`
  adds changed values from the day they take effect (phase start, chat and
  web through `record_setup_value`, approved calibration and setup changes);
  `phases.setup` keeps the latest values.
- `setup_value(coach, "logistics.weekly_checkin")`: one setup value of the active phase.
- `targets(coach, day)`: the targets row in force on `day` in the phase of
  that day, active or ended (base maintenance,
  surplus, expected counted activity, average daily target, MFP goal =
  base + surplus, `mfp_goal_for`).
  `set_targets(...)` adds a row (phase start, approved proposals).
- `daily_target(coach, day)`: base at the step goal + step kcal + counted
  activity + surplus for that day, with macros (see "Steps" below).
- Steps: `day_steps(coach, day, params)` (MFP steps minus run steps; not
  tracked under `steps.not_tracked_below`), `avg_day_steps`,
  `step_kcal_per_step(params, weight)`. A targets row keeps base
  maintenance at the average day steps of its window plus k and that
  average; base at the step goal = base - k x (average - goal), and a day
  gets k x (its steps - goal) on top. So the step goal only moves where "0"
  is shown; on an average-steps day the target is base + sessions + surplus
  (= the MFP goal on a rest day).
- `macros(params, kcal, weight_kg)`, `macro_reference_weight(coach, phase, day)`,
  `trend_weight(coach, day)`, `phase_week(phase, day)`, `in_glycogen_window(coach, day)`.
- `maintenance_estimate(coach, end, params)`: back-calculated from logged
  intake and the weight trend over 3+ usable weeks, with its inputs (window,
  intake, weight change, usable weeks, the activity base maintenance takes
  off) for the model to propose a number from; `unusable_days` are the
  dates it leaves out.
- `on_confirmed`: hooks run once after a phase start is confirmed (the MFP
  goal is set there, features/phase_goal.py).

Setup collection (features/phase_start.py): `open_setup`, `pending_setup`,
`prefill`, `preview`.
"""

import datetime
import json
import statistics
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from . import cut, daycheck, history, macro_room

if TYPE_CHECKING:
    from .core import Coach

Date = datetime.date
DAY = datetime.timedelta(days=1)

# Prefill thresholds: below these code reads nothing and the coach asks.
INTAKE_DAYS = 7  # last diet intake = average of the last 7 complete days ...
MIN_LOGGED_DAYS = 5  # ... of which at least this many are logged
TREND_DAYS = 7  # 7-day trend weight ...
MIN_TREND_WEIGH_INS = 3  # ... from at least this many weigh-ins
MAX_ESTIMATE_WEEKS = 6  # the maintenance estimate uses at most the last 6 usable weeks
ACTIVITY_DAYS = 28  # expected counted activity when no estimate window exists
HISTORY_WEEKS = 16  # as far back as the first sync reads

# Setup values that are calibration (the activity each session counts).
CALIBRATION_KEYS = ("run_kcal_discount", "wrestling_kcal_per_session", "lifting_kcal_per_session")
# The targets row an approved calibration change adds (its targets recomputed, surplus unchanged);
# also the `setup_changes` source of the calibrated values.
CALIBRATION_SOURCE = "calibration"
# Other `setup_changes` (and targets) sources: the confirmed phase start, a
# setup value changed during the phase that doesn't move targets (chat and
# web, `record_setup_value`, applied directly), and an approved setup change
# that does (setup_targets.py; ref: the proposal id). Its targets row has the
# source SETUP_CHANGE_SOURCE when the average daily target moved (a calorie
# change, `target_history`), else CALIBRATION_SOURCE.
PHASE_START_SOURCE = "phase_start"
SETUP_VALUE_SOURCE = "setup_value"
SETUP_CHANGE_SOURCE = "setup_change"


# --- phases ---------------------------------------------------------------------


def active(coach: "Coach") -> dict[str, Any] | None:
    row = coach.db.one("SELECT * FROM phases WHERE status = 'active'")
    return _phase(row) if row else None


def latest(coach: "Coach") -> dict[str, Any] | None:
    """The active phase, else the most recently ended one."""
    row = coach.db.one("SELECT * FROM phases ORDER BY status = 'active' DESC, started_at DESC LIMIT 1")
    return _phase(row) if row else None


def get(coach: "Coach", phase_row_id: str) -> dict[str, Any] | None:
    row = coach.db.one("SELECT * FROM phases WHERE id = ?", (phase_row_id,))
    return _phase(row) if row else None


def on(coach: "Coach", day: Date) -> dict[str, Any] | None:
    """The phase whose span (start_date..end_date, open-ended while active)
    covers `day`, or None. Spans don't overlap: a phase ends the day before
    the next one starts."""
    row = coach.db.one(
        "SELECT * FROM phases WHERE start_date <= ? AND (end_date IS NULL OR end_date >= ?)"
        " ORDER BY start_date DESC, started_at DESC LIMIT 1", (day.isoformat(), day.isoformat()))
    return _phase(row) if row else None


def end_active(coach: "Coach", at: datetime.datetime, end_date: Date) -> None:
    """End the active phase (if any): status 'ended', `ended_at` = `at`, its
    last day `end_date`. Call inside the caller's transaction."""
    coach.db.execute("UPDATE phases SET status = 'ended', ended_at = ?, end_date = ? WHERE status = 'active'",
                     (at.isoformat(timespec="seconds"), end_date.isoformat()))


def _phase(row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "phase_id": row["phase_id"],
        "status": row["status"],
        "start_date": row["start_date"],
        "end_date": row["end_date"],
        "setup": current_setup(json.loads(row["setup"])),
        "first_change_applied": row["first_change_applied_at"] is not None,
        "started_at": row["started_at"],
        "ended_at": row["ended_at"],
    }


def setup_value(coach: "Coach", key: str) -> Any:
    """A setup value of the active phase by key path, e.g. "photos_enabled" or
    "logistics.evening_reminder_time". None without an active phase."""
    phase = active(coach)
    value: Any = phase["setup"] if phase else None
    for part in key.split("."):
        value = value.get(part) if isinstance(value, dict) else None
    return value


def params(coach: "Coach") -> dict[str, Any]:
    """Core params merged with the active phase's params and setup values
    (core params alone without an active phase)."""
    phase = active(coach)
    if phase is None:
        return coach.skills.params()
    return params_for(coach.skills, phase["phase_id"], phase["setup"])


def params_on(coach: "Coach", day: Date) -> dict[str, Any]:
    """Core params merged with the params of the phase of `day` (`on`) and
    its setup values in force that day (core params alone outside a phase)."""
    phase = on(coach, day)
    if phase is None:
        return coach.skills.params()
    return params_for(coach.skills, phase["phase_id"], setup_on(coach, phase, day))


# --- setup history ----------------------------------------------------------------


# Setup values that no longer exist (coach-control 06: the daily message limit).
# Setups stored before keep them; they are dropped when read.
OBSOLETE_LOGISTICS = ("max_unprompted_messages_per_day",)


def current_setup(setup: dict[str, Any]) -> dict[str, Any]:
    """`setup` (nested, as stored) without the obsolete values."""
    logistics = setup.get("logistics")
    if isinstance(logistics, dict) and any(k in logistics for k in OBSOLETE_LOGISTICS):
        setup = {**setup, "logistics": {k: v for k, v in logistics.items() if k not in OBSOLETE_LOGISTICS}}
    return setup


def flat_setup(setup: dict[str, Any]) -> dict[str, Any]:
    """Setup values by key as `setup_changes` stores them (logistics as `logistics.<field>`)."""
    out = {k: v for k, v in setup.items() if k != "logistics"}
    out.update({f"logistics.{k}": v for k, v in (setup.get("logistics") or {}).items()})
    return out


def _nested(flat: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in flat.items():
        if key.startswith("logistics."):
            out.setdefault("logistics", {})[key.split(".", 1)[1]] = value
        else:
            out[key] = value
    return out


def record_setup_change(coach: "Coach", phase_row_id: str, values: dict[str, Any], *, valid_from: Date,
                        source: str, now: datetime.datetime, ref: str | None = None) -> None:
    """Store setup values (`flat_setup` keys) in force from `valid_from`; a
    later row for the same key and day wins. Call inside the caller's
    transaction, next to the update of `phases.setup` (the latest values)."""
    at = now.isoformat(timespec="seconds")
    for key, value in values.items():
        coach.db.execute(
            "INSERT INTO setup_changes (phase_row_id, key, value, valid_from, source, ref, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (phase_row_id, key, json.dumps(value), valid_from.isoformat(), source, ref, at))


def setup_history(coach: "Coach", phase_row_id: str, key: str) -> list[dict[str, Any]]:
    """The `setup_changes` rows of one key, oldest first: {id, value (decoded),
    valid_from, source, ref}."""
    rows = coach.db.all("SELECT id, value, valid_from, source, ref FROM setup_changes"
                        " WHERE phase_row_id = ? AND key = ? ORDER BY valid_from, id", (phase_row_id, key))
    return [{**dict(r), "value": json.loads(r["value"])} for r in rows]


def changed_together(coach: "Coach", phase_row_id: str, source: str, ref: str) -> list[str]:
    """The keys one approved change (its `source` and `ref`) recorded."""
    return [r["key"] for r in coach.db.all("SELECT DISTINCT key FROM setup_changes WHERE phase_row_id = ?"
                                           " AND source = ? AND ref = ? ORDER BY id", (phase_row_id, source, ref))]


def delete_setup_change(coach: "Coach", row_id: int) -> None:
    """Remove one `setup_changes` row: only one made today, so no past day
    changes (an undo of an earlier change records the value back instead).
    Call inside the caller's transaction, next to `store_setup`."""
    coach.db.execute("DELETE FROM setup_changes WHERE id = ?", (row_id,))


def store_setup(coach: "Coach", phase_row_id: str, setup: dict[str, Any]) -> None:
    """The phase's latest setup values (`phases.setup`). Call inside the
    caller's transaction, next to the `setup_changes` row(s) that say from when."""
    coach.db.execute("UPDATE phases SET setup = ? WHERE id = ?", (json.dumps(setup), phase_row_id))


def with_setup_values(setup: dict[str, Any], flat: dict[str, Any]) -> dict[str, Any]:
    """A copy of `setup` (nested, as stored) with `flat` values (`flat_setup`
    keys, `logistics.<field>` included) in place; a value of `UNSET`
    removes the key (the phase's default applies again)."""
    out = json.loads(json.dumps(setup))
    for key, value in flat.items():
        group, field = (out.setdefault("logistics", {}), key.split(".", 1)[1]) if key.startswith("logistics.") \
            else (out, key)
        if value is UNSET:
            group.pop(field, None)
        else:
            group[field] = value
    return out


UNSET = object()  # `with_setup_values`: the key is removed


def setup_on(coach: "Coach", phase: dict[str, Any], day: Date) -> dict[str, Any]:
    """`phase`'s setup values in force on `day`: per key the latest change
    valid on or before `day` (a key first set later is absent); keys with no
    history at all come from `phase["setup"]`."""
    rows = coach.db.all("SELECT key, value, valid_from FROM setup_changes WHERE phase_row_id = ?"
                        " ORDER BY valid_from, id", (phase["id"],))
    known = {r["key"] for r in rows}
    flat = {k: v for k, v in flat_setup(phase["setup"]).items() if k not in known}
    for r in rows:
        if r["valid_from"] <= day.isoformat():
            flat[r["key"]] = json.loads(r["value"])
    return _nested(flat)


def params_for(skills, phase_id: str, setup: dict[str, Any]) -> dict[str, Any]:
    merged = skills.params(phase_id)
    activity = merged["activity"]
    for key in CALIBRATION_KEYS:
        if setup.get(key) is not None:
            activity[key] = setup[key]
    logistics = setup.get("logistics") or {}
    if logistics.get("soft_floor_min_days") is not None:
        activity["soft_floor_min_days"] = logistics["soft_floor_min_days"]
    for key in ("weekly_checkin", "evening_reminder_time"):
        if logistics.get(key) is not None:
            merged["messaging"][key] = logistics[key]
    if setup.get("fat_g_per_kg_start") is not None:
        merged["macros"]["fat_g_per_kg_start"] = setup["fat_g_per_kg_start"]
    if setup.get("photos_enabled") is not None:
        merged["measurements"]["photos_enabled"] = setup["photos_enabled"]
    if setup.get("step_goal") is not None:
        merged["steps"]["step_goal"] = setup["step_goal"]
    if setup.get("block_weeks") is not None:
        merged["reviews"]["block_weeks"] = setup["block_weeks"]
    if "time_goal_weeks" in setup:
        merged["time_goal_weeks"] = setup["time_goal_weeks"]
    if phase_id == cut.PHASE_ID and setup.get("deficit_kcal") is not None:
        cut.apply(merged, setup["deficit_kcal"])  # the setup's deficit and its band
    return merged


def phase_week(phase: dict[str, Any], day: Date) -> int:
    """1 for the start date and the six days after it, and so on (0 or less before the start)."""
    return (day - Date.fromisoformat(phase["start_date"])).days // 7 + 1


def in_glycogen_window(coach: "Coach", day: Date) -> bool:
    phase = on(coach, day)
    if phase is None:
        return False
    week = phase_week(phase, day)
    return 1 <= week <= params_on(coach, day).get("glycogen_window_weeks", 0)


# --- targets --------------------------------------------------------------------


def set_targets(coach: "Coach", phase_row_id: str, values: dict[str, Any], *, valid_from: Date, source: str,
                now: datetime.datetime, ref: str | None = None) -> None:
    """Add a targets row. `values`: base_maintenance_kcal (at the average
    day steps), surplus_kcal, avg_activity_kcal, maintenance_estimate_kcal,
    avg_daily_target_kcal, mfp_goal {kcal, protein_g, carbs_g, fat_g}, and
    the step model step_kcal_per_step, avg_day_steps (None: no step
    adjustment). Call inside the caller's transaction."""
    coach.db.execute(
        "INSERT INTO targets (phase_row_id, valid_from, source, ref, base_maintenance_kcal, surplus_kcal,"
        " avg_activity_kcal, maintenance_estimate_kcal, avg_daily_target_kcal, mfp_goal, step_kcal_per_step,"
        " avg_day_steps, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (phase_row_id, valid_from.isoformat(), source, ref, values["base_maintenance_kcal"], values["surplus_kcal"],
         values["avg_activity_kcal"], values["maintenance_estimate_kcal"], values["avg_daily_target_kcal"],
         json.dumps(values["mfp_goal"]), values.get("step_kcal_per_step"), values.get("avg_day_steps"),
         now.isoformat(timespec="seconds")),
    )


def targets(coach: "Coach", day: Date | None = None) -> dict[str, Any] | None:
    """The targets in force on `day` (default today) in the phase of that
    day (`on`: the active phase, or an ended one for its days)."""
    day = day or coach.clock.now().date()
    phase = on(coach, day)
    if phase is None:
        return None
    row = coach.db.one(
        "SELECT * FROM targets WHERE phase_row_id = ? AND valid_from <= ? ORDER BY valid_from DESC, id DESC LIMIT 1",
        (phase["id"], day.isoformat()),
    )
    return _targets(row) if row else None


def target_history(coach: "Coach") -> list[dict[str, Any]]:
    """The active phase's calorie changes as targets rows, oldest first: the
    phase start and approved calorie changes. Rows from calibration changes
    (source CALIBRATION_SOURCE) are in force (`targets`) but left out here:
    they don't change the surplus, so they don't restart the lockout."""
    phase = active(coach)
    if phase is None:
        return []
    return [_targets(r) for r in coach.db.all("SELECT * FROM targets WHERE phase_row_id = ? AND source != ? ORDER BY id",
                                              (phase["id"], CALIBRATION_SOURCE))]


def _targets(row) -> dict[str, Any]:
    out = {k: row[k] for k in ("valid_from", "source", "ref", "base_maintenance_kcal", "surplus_kcal",
                               "avg_activity_kcal", "maintenance_estimate_kcal", "avg_daily_target_kcal",
                               "step_kcal_per_step", "avg_day_steps")}
    out["mfp_goal"] = json.loads(row["mfp_goal"])
    out["mfp_goal_kcal"] = out["mfp_goal"]["kcal"]
    return out


def daily_target(coach: "Coach", day: Date) -> dict[str, Any] | None:
    """`day`'s target: base at the step goal + step kcal + counted activity
    + surplus, with macros at the macro reference weight. `steps` is the step
    part (None for a targets row without a step model); today's steps are
    provisional until the day ends. Phase, targets and setup values are
    those of `day`, so an ended phase's days keep theirs. None outside a
    phase."""
    from .features import training_plan  # features import this module

    phase = on(coach, day)
    current = targets(coach, day)
    if phase is None or current is None or phase_week(phase, day) < 1:
        return None
    p = params_on(coach, day)
    activity = training_plan.counted_activity_on(coach, day, p["activity"],
                                                 planned_from=Date.fromisoformat(phase["start_date"]))
    steps = step_part(coach, day, current, p)
    base_at_goal = steps["base_at_goal_kcal"] if steps else current["base_maintenance_kcal"]
    # = base at goal + k x (steps - goal): exact, so an average-steps day is base + sessions + surplus
    vs_average = steps["exact_vs_average"] if steps else 0
    kcal = current["base_maintenance_kcal"] + vs_average + activity["kcal"] + current["surplus_kcal"]
    return {
        "date": day.isoformat(),
        "kcal": round(kcal),
        "base_maintenance_kcal": round(current["base_maintenance_kcal"]),
        "base_at_step_goal_kcal": round(base_at_goal),
        "surplus_kcal": round(current["surplus_kcal"]),
        "steps": steps and {k: v for k, v in steps.items() if k not in ("base_at_goal_kcal", "exact_vs_average")},
        "activity": activity,
        "macros": macros(p, kcal, macro_reference_weight(coach, phase, day)),
    }


# --- steps ----------------------------------------------------------------------


def step_kcal_per_step(p: dict[str, Any], weight_kg: float) -> float:
    """k: kcal_per_step_at_70kg x weight / 70 x share."""
    s = p["steps"]
    return s["kcal_per_step_at_70kg"] * weight_kg / 70 * s["share"]


def day_steps(coach: "Coach", day: Date, p: dict[str, Any]) -> dict[str, Any]:
    """{raw, steps, tracked, run_steps_removed}: MFP's steps minus the steps of
    Strava runs and of reported sessions with a distance (x run_steps_per_km,
    floor 0). Under not_tracked_below raw steps (or none) the day is not
    tracked: `steps` None."""
    from .features import training_plan  # features import this module

    s = p["steps"]
    record = history.day(coach.db, day.isoformat())
    raw = record["steps"] if record else None
    if raw is None or raw < s["not_tracked_below"]:
        return {"raw": raw, "steps": None, "tracked": False, "run_steps_removed": 0}
    strava = [e for e in record["exercises"] if e["run"] and (e["source"] or "").lower() == "strava"]
    km = sum(e["distance_km"] or 0 for e in strava)
    for report in training_plan.statuses(coach, day):
        synced_run = report["type"] == "run" and report["status"] == "done" and strava  # Strava's distance counts
        if report["status"] in ("done", "extra") and report["distance_km"] and not synced_run:
            km += report["distance_km"]
    removed = min(raw, round(km * s["run_steps_per_km"]))
    return {"raw": raw, "steps": raw - removed, "tracked": True, "run_steps_removed": removed}


def avg_day_steps(coach: "Coach", days: list[Date], p: dict[str, Any]) -> float | None:
    """Mean day steps over the tracked days among `days`; None if none is tracked."""
    tracked = [d["steps"] for d in (day_steps(coach, day, p) for day in days) if d["tracked"]]
    return statistics.fmean(tracked) if tracked else None


def step_part(coach: "Coach", day: Date, current: dict[str, Any], p: dict[str, Any]) -> dict[str, Any] | None:
    """The step part of `day`'s target under the targets row `current`: base
    at the step goal and k x (day steps - goal). A day that isn't tracked
    counts at the window's average (no step adjustment)."""
    k, avg = current.get("step_kcal_per_step"), current.get("avg_day_steps")
    if k is None or avg is None:
        return None
    goal = p["steps"]["step_goal"]
    d = day_steps(coach, day, p)
    counted = d["steps"] if d["tracked"] else avg
    return {**d, "goal": goal, "avg_day_steps": round(avg), "kcal_per_1000_steps": round(k * 1000, 1),
            "kcal": round(k * (counted - goal)), "exact_vs_average": k * (counted - avg),
            "base_at_goal_kcal": current["base_maintenance_kcal"] - k * (avg - goal)}


def macros(p: dict[str, Any], kcal: float, weight_kg: float) -> dict[str, Any]:
    """Protein and fat in g/kg of `weight_kg`, carbs the remainder (grams rounded)."""
    protein = p["macros"]["protein_g_per_kg"] * weight_kg
    fat = p["macros"]["fat_g_per_kg_start"] * weight_kg
    carbs = (kcal - protein * 4 - fat * 9) / 4
    return {"protein_g": round(protein), "fat_g": round(fat), "carbs_g": round(carbs),
            "protein_g_per_kg": p["macros"]["protein_g_per_kg"], "fat_g_per_kg": p["macros"]["fat_g_per_kg_start"],
            "reference_weight_kg": round(weight_kg, 1)}


def trend_weight(coach: "Coach", day: Date) -> float | None:
    """Mean of the non-outlier weigh-ins in the 7 days ending `day`; None
    with fewer than MIN_TREND_WEIGH_INS."""
    weights = list(history.weigh_ins(coach.db, (day - (TREND_DAYS - 1) * DAY).isoformat(), day.isoformat()).values())
    return round(statistics.fmean(weights), 2) if len(weights) >= MIN_TREND_WEIGH_INS else None


def macro_reference_weight(coach: "Coach", phase: dict[str, Any], day: Date) -> float:
    """The weight macros use on `day` in `phase`: the starting trend weight in
    phase week 1, then the 7-day trend at the end of the previous phase week
    (recalculated weekly), falling back to the starting trend weight."""
    start_weight = phase["setup"]["starting_trend_weight_kg"]
    week = phase_week(phase, day)
    if week <= 1:
        return start_weight
    week_start = Date.fromisoformat(phase["start_date"]) + (week - 1) * 7 * DAY
    return trend_weight(coach, week_start - DAY) or start_weight


# --- maintenance estimate --------------------------------------------------------


# How the back-calculation treats activity, for the model to explain (maintenance_estimate.schema.json).
ACTIVITY_HOW = ("The back-calculation is all-in: it comes from what was eaten while the weight moved, so it "
                "includes every activity in its window. Base maintenance = all-in minus the window's average "
                "counted activity (Strava runs at the run discount, lifting and wrestling sessions at their kcal "
                "per session); each day's target adds that day's counted activity back. Steps are not taken "
                "off: the base is at the window's average day steps, and step kcal move each day around it.")


def maintenance_estimate(coach: "Coach", end: Date, p: dict[str, Any], *,
                         planned_from: Any = None) -> dict[str, Any]:
    """Back-calculated maintenance from the most recent run of usable weeks
    ending at or before `end` (each week fully logged with no unconfirmed
    partial day (daycheck.py), enough weigh-ins, no note marking it unusable, outside an earlier phase's glycogen window):
    average intake - weight change x kcal_per_kg / days between the first and
    last week. `value` needs `maintenance_estimate.min_window_weeks` weeks;
    otherwise it is None and `missing` says why.

    Also its inputs (maintenance_estimate.schema.json), with any number of
    usable weeks: the window, `usable_weeks`, `avg_intake_kcal`,
    `weight_change_kg` and the raw `back_calculated_kcal` (from 2 weeks), and
    `activity`: the average counted activity base maintenance takes off (over
    the window, or the last ACTIVITY_DAYS days without a value; planned
    wrestling counts from `planned_from`, by default the active phase's
    start) and the base it gives. Phase start and the phase review hand
    these to the model, which proposes a number; the user's value wins."""
    cfg = p["maintenance_estimate"]
    need = cfg["min_window_weeks"]
    first = end - HISTORY_WEEKS * 7 * DAY + DAY
    days = {d["date"]: d for d in history.days(coach.db, first.isoformat(), end.isoformat())}
    weights = history.weigh_ins(coach.db, first.isoformat(), end.isoformat())
    blocked = _unusable_days(coach, first, end, cfg) | daycheck.incomplete_days(coach, first, end, p)
    run: list[tuple[Date, Date]] = []
    for k in range(HISTORY_WEEKS):
        week_end = end - 7 * k * DAY
        week_start = week_end - 6 * DAY
        dates = [(week_start + n * DAY).isoformat() for n in range(7)]
        usable = (
            all(d in days and days[d]["logged"] and days[d]["kcal"] is not None for d in dates)
            and sum(d in weights for d in dates) >= p["data"]["min_weighins_per_week"]
            and not any(d in blocked for d in dates)
        )
        if usable:
            run.append((week_start, week_end))
            if len(run) == MAX_ESTIMATE_WEEKS:
                break
        elif run:
            break
    run.reverse()
    out: dict[str, Any] = {"value": None, "usable_weeks": len(run), "min_weeks": need, "start": None, "end": None,
                           "avg_intake_kcal": None, "weight_change_kg": None, "back_calculated_kcal": None}
    raw = None
    if run:
        window = [(run[0][0] + n * DAY).isoformat() for n in range((run[-1][1] - run[0][0]).days + 1)]
        intake = statistics.fmean(days[d]["kcal"] for d in window)
        out.update(start=window[0], end=window[-1], avg_intake_kcal=round(intake))
    if len(run) >= 2:

        def week_avg(week: tuple[Date, Date]) -> float:
            return statistics.fmean(w for d, w in weights.items() if week[0].isoformat() <= d <= week[1].isoformat())

        change = week_avg(run[-1]) - week_avg(run[0])
        raw = intake - change * cfg["kcal_per_kg"] / ((len(run) - 1) * 7)
        out.update(weight_change_kg=round(change, 2), back_calculated_kcal=round(raw))
    if raw is not None and len(run) >= need:
        out["value"] = round(raw)
        span = (run[0][0], run[-1][1])
    else:
        out["missing"] = (f"needs {need} usable weeks (fully logged, at least "
                          f"{p['data']['min_weighins_per_week']} weigh-ins) in a row; the history has {len(run)}")
        span = (end - (ACTIVITY_DAYS - 1) * DAY, end)
    out["activity"] = _estimate_activity(coach, span, p, raw if out["value"] is not None else None, planned_from)
    return out


def avg_counted_activity(coach: "Coach", start: Date, end: Date, activity: dict[str, Any], *,
                         planned_from: Any = None) -> float:
    """The average counted activity a day from `start` to `end` (inclusive)
    with the `activity` params (calibration values): what base maintenance
    takes off, and what a calibration change moves. `planned_from`: planned
    wrestling counts from that day (by default the active phase's start).
    Raises ValueError when a calibration value the days need isn't set."""
    from .features import training_plan  # features import this module

    kwargs = {} if planned_from is None else {"planned_from": planned_from}
    return statistics.fmean(training_plan.counted_activity_on(coach, start + n * DAY, activity, **kwargs)["kcal"]
                            for n in range((end - start).days + 1))


def calibration_shift(coach: "Coach", old: dict[str, Any], new: dict[str, Any], today: Date) -> float:
    """How much the expected counted activity a day moves from the `old` to
    the `new` activity params (calibration values), over the ACTIVITY_DAYS
    days before `today`: a calibration change mid-phase."""
    if all(old[k] == new[k] for k in CALIBRATION_KEYS):
        return 0.0
    start, end = today - ACTIVITY_DAYS * DAY, today - DAY
    return avg_counted_activity(coach, start, end, new) - avg_counted_activity(coach, start, end, old)


def _estimate_activity(coach: "Coach", span: tuple[Date, Date], p: dict[str, Any], all_in: float | None,
                       planned_from: Any) -> dict[str, Any]:
    """The average counted activity over `span` and the base maintenance it gives from `all_in`."""
    out: dict[str, Any] = {"start": span[0].isoformat(), "end": span[1].isoformat(), "avg_counted_kcal": None,
                           "base_kcal": None, "how": ACTIVITY_HOW}
    try:
        avg = avg_counted_activity(coach, *span, p["activity"], planned_from=planned_from)
    except ValueError as exc:  # a calibration value the window needs isn't set yet (phase start)
        out["missing"] = str(exc)
        return out
    out["avg_counted_kcal"] = round(avg)
    if all_in is not None:
        out["base_kcal"] = round(all_in - avg)
    return out


def unusable_days(coach: "Coach", start: Date, end: Date, p: dict[str, Any]) -> set[str]:
    """Dates in start..end the maintenance estimate leaves out: marked unusable
    by a note, in a phase's glycogen window, or incomplete (daycheck.py)."""
    return _unusable_days(coach, start, end, p["maintenance_estimate"]) | daycheck.incomplete_days(coach, start, end, p)


def _unusable_days(coach: "Coach", start: Date, end: Date, cfg: dict[str, Any]) -> set[str]:
    from .features import context_notes

    out: set[str] = set()
    for note in context_notes.between(coach, start, end):
        if note["suggest_unusable"] == "yes":
            out |= _dates(max(start, Date.fromisoformat(note["applies_from"])),
                          min(end, Date.fromisoformat(note["applies_to"] or end.isoformat())))
    if cfg["exclude_glycogen_window"]:
        for row in coach.db.all("SELECT phase_id, start_date FROM phases"):
            weeks = coach.skills.params(row["phase_id"]).get("glycogen_window_weeks", 0)
            begin = Date.fromisoformat(row["start_date"])
            out |= _dates(begin, begin + (weeks * 7 - 1) * DAY)
    return out


def _dates(start: Date, end: Date) -> set[str]:
    return {(start + n * DAY).isoformat() for n in range((end - start).days + 1)}


# --- setup collection -------------------------------------------------------------


def open_setup(coach: "Coach") -> dict[str, Any] | None:
    """The setup being collected or waiting for confirm, if any."""
    row = coach.db.one(
        "SELECT * FROM phase_setups WHERE status IN ('collecting', 'pending') ORDER BY created_at DESC LIMIT 1"
    )
    return _setup(row) if row else None


def pending_setup(coach: "Coach") -> dict[str, Any] | None:
    setup = open_setup(coach)
    return setup if setup and setup["status"] == "pending" else None


def get_setup(coach: "Coach", setup_id: str) -> dict[str, Any] | None:
    row = coach.db.one("SELECT * FROM phase_setups WHERE id = ?", (setup_id,))
    return _setup(row) if row else None


def _setup(row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "phase_id": row["phase_id"],
        "status": row["status"],
        "values": current_setup(json.loads(row["setup_values"])),
        "preview": json.loads(row["preview"]) if row["preview"] else None,
        "preview_no": row["preview_no"],
        "turns": json.loads(row["turns"]),
        "updated_at": row["updated_at"],
    }


def prefill(coach: "Coach", phase_id: str, now: datetime.datetime,
            values: dict[str, Any] | None = None) -> dict[str, Any]:
    """What code can read from the synced history, each as {value, source} or
    {value: None, missing: why}: last diet intake, starting trend weight,
    maintenance estimate. The maintenance estimate also carries
    `back_calculation` (`maintenance_estimate`, with or without a value; the
    activity counted with the setup `values` recorded so far), for the model
    to propose a number from."""
    today = now.date()
    yesterday = today - DAY
    p = params_for(coach.skills, phase_id, values or {})
    out: dict[str, Any] = {}

    first = yesterday - (INTAKE_DAYS - 1) * DAY
    # unconfirmed suspected partial days count as unlogged; say so, so the user can confirm them
    incomplete = daycheck.incomplete_days(coach, first, yesterday, p)
    logged = [d for d in history.days(coach.db, first.isoformat(), yesterday.isoformat())
              if d["logged"] and d["kcal"] is not None and d["date"] not in incomplete]
    left_out = ""
    if incomplete:
        n = len(incomplete)
        left_out = (f"; left out {n} day{'s' if n > 1 else ''} that look partly logged "
                    f"({', '.join(sorted(incomplete))}): likely partial unless the user confirms "
                    f"{'they were' if n > 1 else 'it was'} complete")
    if len(logged) >= MIN_LOGGED_DAYS:
        out["starting_calories_kcal"] = {
            "value": round(statistics.fmean(d["kcal"] for d in logged)),
            "source": f"MFP: daily average of the {len(logged)} logged days {first} to {yesterday}{left_out}",
        }
    else:
        out["starting_calories_kcal"] = {
            "value": None,
            "missing": (f"only {len(logged)} of the {INTAKE_DAYS} days {first} to {yesterday} are "
                        f"fully logged in MFP{left_out}"),
        }

    weight = trend_weight(coach, today)
    start = today - (TREND_DAYS - 1) * DAY
    if weight is not None:
        out["starting_trend_weight_kg"] = {"value": round(weight, 1),
                                           "source": f"MFP: mean of the weigh-ins {start} to {today}"}
    else:
        out["starting_trend_weight_kg"] = {
            "value": None, "missing": f"fewer than {MIN_TREND_WEIGH_INS} weigh-ins from {start} to {today}"}

    # the window is before the phase start: planned wrestling doesn't count there
    estimate = maintenance_estimate(coach, yesterday, p, planned_from=today)
    if estimate["value"] is not None:
        out["maintenance_estimate_kcal"] = {
            "value": estimate["value"],
            "source": (f"back-calculated from {estimate['usable_weeks']} weeks {estimate['start']} to "
                       f"{estimate['end']}: average intake {estimate['avg_intake_kcal']} kcal, weight change "
                       f"{estimate['weight_change_kg']:+} kg"),
        }
    else:
        out["maintenance_estimate_kcal"] = {"value": None, "missing": estimate["missing"]}
    out["maintenance_estimate_kcal"]["back_calculation"] = estimate
    return out


# --- preview -----------------------------------------------------------------------


def preview(coach: "Coach", setup: dict[str, Any], now: datetime.datetime) -> dict[str, Any]:
    """The week-1 preview of a complete setup (phase_setup schema): average
    daily target and the MFP goal it sets (base + surplus, `mfp_goal_for`), targets by day type, macros, and
    the targets row confirm stores. Raises ValueError if the numbers don't
    work out: `macro_room.NoRoom`, with the options that would fit, when
    protein and fat leave no room for carbs."""
    p = params_for(coach.skills, setup["phase_id"], setup)
    yesterday = now.date() - DAY
    # the activity window the model saw (prefill): the estimate's, else the last ACTIVITY_DAYS days
    activity = maintenance_estimate(coach, yesterday, p, planned_from=now.date())["activity"]
    window = (Date.fromisoformat(activity["start"]), Date.fromisoformat(activity["end"]))
    days = [window[0] + n * DAY for n in range((window[1] - window[0]).days + 1)]
    # The window is before the phase start: planned wrestling doesn't count there.
    avg_activity = avg_counted_activity(coach, *window, p["activity"], planned_from=now.date())
    avg_steps = avg_day_steps(coach, days, p)
    k = step_kcal_per_step(p, setup["starting_trend_weight_kg"]) if avg_steps is not None else None
    maintenance = setup["maintenance_estimate_kcal"]
    base = maintenance - avg_activity if setup.get("maintenance_includes_activity", True) else maintenance

    start = p["start"]
    if "week1_increase_kcal" in start:
        average = setup["starting_calories_kcal"] + setup["week1_increase_kcal"]
        surplus = average - base - avg_activity
    else:
        surplus = start.get("surplus_kcal", -start.get("deficit_kcal", 0))
        average = base + avg_activity + surplus

    runs = [e["kcal"] for d in history.days(coach.db, days[0].isoformat(), days[-1].isoformat())
            for e in d["exercises"] if e["run"] and (e["source"] or "").lower() == "strava" and e["kcal"]]
    typical_run = statistics.median(runs) * p["activity"]["run_kcal_discount"] if runs else None
    rest = base + surplus
    weight = setup["starting_trend_weight_kg"]
    # carbs >= 0 on the rest day (the lowest target, so the average too), else what would fit
    for kcal, what in ((rest, "the rest-day target"), (average, "the average daily target")):
        if (problem := macro_room.problem(p, weight, kcal, what)) is not None:
            raise macro_room.NoRoom(problem, macro_room.start_options(p, setup, base, rest, weight))
    at_average = macros(p, average, weight)
    goal = mfp_goal_for(p, base, surplus, weight)
    return {
        "phase_id": setup["phase_id"],
        "phase_name": p.get("name", setup["phase_id"]),
        "average_daily_target_kcal": round(average),
        "mfp_goal": goal,
        "daily_targets_kcal": {
            "rest": round(rest),
            "lifting": round(rest + p["activity"]["lifting_kcal_per_session"]),
            "run": round(rest + typical_run) if typical_run is not None else None,
            "wrestling": round(rest + p["activity"]["wrestling_kcal_per_session"]),
        },
        "typical_run_kcal_counted": round(typical_run) if typical_run is not None else None,
        "macros": at_average,
        "base_maintenance_kcal": round(base),
        "steps": {
            "step_goal": p["steps"]["step_goal"],
            "avg_day_steps": round(avg_steps) if avg_steps is not None else None,
            "kcal_per_1000_steps": round(k * 1000, 1) if k is not None else None,
            "base_at_step_goal_kcal": round(base - k * (avg_steps - p["steps"]["step_goal"])) if k is not None
            else None,
        },
        "avg_counted_activity_kcal": round(avg_activity),
        "activity_window": {"start": days[0].isoformat(), "end": days[-1].isoformat()},
        "surplus_kcal": round(surplus),
        "glycogen_window_weeks": p.get("glycogen_window_weeks", 0),
        "glycogen_jump_kg": p.get("glycogen_jump_kg"),
        "targets": {
            "base_maintenance_kcal": base,
            "surplus_kcal": surplus,
            "avg_activity_kcal": avg_activity,
            "maintenance_estimate_kcal": maintenance,
            "avg_daily_target_kcal": average,
            "mfp_goal": goal,
            "step_kcal_per_step": k,
            "avg_day_steps": avg_steps,
        },
    }


def mfp_goal_for(p: dict[str, Any], base: float, surplus: float, weight_kg: float) -> dict[str, Any]:
    """The MFP goal: base maintenance (at the average day steps) + surplus,
    a normal-step rest day (activity and steps off the average come on top,
    exact in the coach's daily targets), macros at that kcal."""
    kcal = base + surplus
    m = macros(p, kcal, weight_kg)
    return {"kcal": round(kcal), "protein_g": m["protein_g"], "carbs_g": m["carbs_g"], "fat_g": m["fat_g"]}


# --- confirm hooks -------------------------------------------------------------------

ConfirmHook = Callable[["Coach", dict[str, Any], datetime.datetime], Awaitable[str | None]]
confirm_hooks: list[ConfirmHook] = []


def on_confirmed(fn: ConfirmHook) -> ConfirmHook:
    """Run `fn(coach, phase, now)` once after a phase start is confirmed (the
    phase and its targets are already stored and the card says so). A hook
    may return a line to add to the confirmation card. The MFP goal write
    (features/phase_goal.py) is one: `phase` has the new phase and
    `targets(coach)` the goal."""
    confirm_hooks.append(fn)
    return fn
