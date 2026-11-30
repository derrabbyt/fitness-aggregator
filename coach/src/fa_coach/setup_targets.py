"""Targets after a setup change mid-phase (coach-control ticket 02). Every
number is code's; nothing here stores anything except `apply`, which runs
only inside an approval (`proposals.approve`, after the user's tap).

- `with_values(setup, flat)`: a setup (nested, as stored) with `flat` values
  (`phases.flat_setup` keys) in place.
- `compute(coach, phase, current, setup, today)`: the targets row `setup`
  gives in place of the phase's setup, from `current` (the targets in force):
  the start formula's part moves, approved calorie changes on top stay.
  - Base maintenance: maintenance minus the expected counted activity (when
    maintenance includes activity), as at the start. Calibration values move
    the expected activity (over the last `phases.ACTIVITY_DAYS` days, as an
    approved calibration change does), so base moves the other way.
  - Surplus: what the phase's start formula gives (`phases.preview`: the
    reverse's starting calories + week-1 increase minus maintenance; a cut's
    deficit from its level or goal) moves by as much as the formula moves.
  - The MFP goal (base + surplus, a rest day) at the macro reference weight
    with the new fat g/kg; the step model's k with a new starting weight.
  Returns {targets, params, weight}.
- `moved(coach, phase, current, new, today)`: whether `new` differs from the
  current targets (at today's reference weight). A change that moves nothing
  (the step goal: it only moves where 0 is shown) applies directly.
- `apply(coach, phase, proposal, current, today, now)`: the approved change:
  the setup, its `setup_changes` rows (source `setup_change`, ref the
  proposal id, so `revert_setup_value` proposes the way back) and a targets
  row from today. Returns the outcome; `mfp_goal` is set when it changed.
- `describe(key, before, after)`, `label(key)`, `value_text(key, value)`: card lines.
"""

import datetime
import json
from typing import TYPE_CHECKING, Any

from . import phases

if TYPE_CHECKING:
    from .core import Coach

Date = datetime.date
DAY = datetime.timedelta(days=1)

LABELS = {
    "starting_calories_kcal": ("Starting calories", " kcal"),
    "starting_trend_weight_kg": ("Starting trend weight", " kg"),
    "maintenance_estimate_kcal": ("Maintenance estimate", " kcal"),
    "maintenance_includes_activity": ("Maintenance includes activity", ""),
    "run_kcal_discount": ("Run kcal discount", ""),
    "wrestling_kcal_per_session": ("Wrestling kcal per session", " kcal"),
    "lifting_kcal_per_session": ("Lifting kcal per session", " kcal"),
    "fat_g_per_kg_start": ("Fat", " g/kg"),
    "week1_increase_kcal": ("Week-1 increase", " kcal"),
    "cut_level": ("Cut level", ""),
    "goal": ("Goal", ""),
    "deficit_kcal": ("Deficit", " kcal"),
    "step_goal": ("Step goal", " steps"),
    "end_date": ("End date", ""),
    "time_goal_weeks": ("Time goal", " weeks"),
    "block_weeks": ("Training block", " weeks"),
    "photos_enabled": ("Progress photos", ""),
}


def with_values(setup: dict[str, Any], flat: dict[str, Any]) -> dict[str, Any]:
    out = json.loads(json.dumps(setup))
    for key, value in flat.items():
        if key.startswith("logistics."):
            out.setdefault("logistics", {})[key.split(".", 1)[1]] = value
        else:
            out[key] = value
    return out


def _base(setup: dict[str, Any], activity: float) -> float:
    m = setup["maintenance_estimate_kcal"]
    return m - activity if setup.get("maintenance_includes_activity", True) else m


def _start_surplus(p: dict[str, Any], setup: dict[str, Any], activity: float) -> float:
    """The surplus the phase's start formula gives (phases.preview)."""
    start = p["start"]
    if "week1_increase_kcal" in start:
        return setup["starting_calories_kcal"] + setup["week1_increase_kcal"] - _base(setup, activity) - activity
    return start.get("surplus_kcal", -start.get("deficit_kcal", 0))


def _activity_shift(coach: "Coach", old_p: dict[str, Any], new_p: dict[str, Any], today: Date) -> float:
    """How much the expected counted activity a day moves with new calibration values."""
    if all(old_p["activity"][k] == new_p["activity"][k] for k in phases.CALIBRATION_KEYS):
        return 0.0
    from .features import training_plan  # features import this module

    window = [today - n * DAY for n in range(1, phases.ACTIVITY_DAYS + 1)]

    def avg(p: dict[str, Any]) -> float:
        return sum(training_plan.counted_activity_on(coach, d, p["activity"])["kcal"] for d in window) / len(window)

    return avg(new_p) - avg(old_p)


def compute(coach: "Coach", phase: dict[str, Any], current: dict[str, Any], setup: dict[str, Any],
            today: Date) -> dict[str, Any]:
    old_setup = phase["setup"]
    old_p = phases.params_for(coach.skills, phase["phase_id"], old_setup)
    new_p = phases.params_for(coach.skills, phase["phase_id"], setup)
    activity = current["avg_activity_kcal"]
    new_activity = activity + _activity_shift(coach, old_p, new_p, today)
    base = current["base_maintenance_kcal"] + _base(setup, new_activity) - _base(old_setup, activity)
    surplus = current["surplus_kcal"] + _start_surplus(new_p, setup, activity) - _start_surplus(old_p, old_setup, activity)
    average = (current["avg_daily_target_kcal"] + (base - current["base_maintenance_kcal"])
               + (new_activity - activity) + (surplus - current["surplus_kcal"]))
    weight = phases.macro_reference_weight(coach, {**phase, "setup": setup}, today)
    k = current["step_kcal_per_step"]
    if k is not None and setup["starting_trend_weight_kg"] != old_setup["starting_trend_weight_kg"]:
        k = phases.step_kcal_per_step(new_p, setup["starting_trend_weight_kg"])
    targets = {"base_maintenance_kcal": base, "surplus_kcal": surplus, "avg_activity_kcal": new_activity,
               "maintenance_estimate_kcal": setup["maintenance_estimate_kcal"], "avg_daily_target_kcal": average,
               "mfp_goal": phases.mfp_goal_for(new_p, base, surplus, weight),
               "step_kcal_per_step": k, "avg_day_steps": current["avg_day_steps"]}
    return {"targets": targets, "params": new_p, "weight": weight}


def _shape(t: dict[str, Any]) -> tuple:
    k = t["step_kcal_per_step"]
    return (round(t["base_maintenance_kcal"]), round(t["surplus_kcal"]), round(t["avg_activity_kcal"]),
            round(t["avg_daily_target_kcal"]), round(t["maintenance_estimate_kcal"]),
            tuple(sorted(t["mfp_goal"].items())), None if k is None else round(k, 6))


def moved(coach: "Coach", phase: dict[str, Any], current: dict[str, Any], new: dict[str, Any], today: Date) -> bool:
    p = phases.params_for(coach.skills, phase["phase_id"], phase["setup"])
    now = {**current, "mfp_goal": phases.mfp_goal_for(p, current["base_maintenance_kcal"], current["surplus_kcal"],
                                                      phases.macro_reference_weight(coach, phase, today))}
    return _shape(now) != _shape(new)


def apply(coach: "Coach", phase: dict[str, Any], proposal: dict[str, Any], current: dict[str, Any], today: Date,
          now: datetime.datetime) -> dict[str, Any]:
    """Call inside the approval's transaction."""
    values = proposal["new_values"]
    flat = phases.flat_setup(phase["setup"])
    before = {k: flat.get(k) for k in values}
    setup = with_values(phase["setup"], values)
    new = compute(coach, phase, current, setup, today)["targets"]
    coach.db.execute("UPDATE phases SET setup = ? WHERE id = ?", (json.dumps(setup), phase["id"]))
    phases.record_setup_change(coach, phase["id"], values, valid_from=today, source=phases.SETUP_CHANGE_SOURCE,
                               now=now, ref=proposal["id"])
    was, average = round(current["avg_daily_target_kcal"]), round(new["avg_daily_target_kcal"])
    source = phases.SETUP_CHANGE_SOURCE if average != was else phases.CALIBRATION_SOURCE
    phases.set_targets(coach, phase["id"], new, valid_from=today, source=source, now=now, ref=proposal["id"])
    goal = new["mfp_goal"] if new["mfp_goal"] != current["mfp_goal"] else None
    old_goal = round(current["mfp_goal"]["kcal"])
    changes = "; ".join(describe(k, before[k], v) for k, v in values.items())
    effect = (f"Your average daily target is now {average:,} kcal (was {was:,})." if average != was
              else f"Your average daily target stays {was:,} kcal.")
    shown = (f"MyFitnessPal's goal: {goal['kcal']:,} kcal (was {old_goal:,}), a rest day; activity comes on top."
             if goal else f"MyFitnessPal's goal stays {old_goal:,} kcal.")
    return {"applied_on": today.isoformat(), "before": before, "after": values,
            "avg_daily_target_before_kcal": was, "avg_daily_target_after_kcal": average,
            "mfp_goal": goal, "mfp_goal_status": None,
            "summary": f"{changes}. From today. {effect} {shown}"}


# --- card text ---------------------------------------------------------------------------


def label(key: str) -> str:
    return LABELS.get(key, (key.replace("_", " ").capitalize(), ""))[0]


def value_text(key: str, value: Any) -> str:
    unit = LABELS.get(key, ("", ""))[1]
    if value is None:
        return "none"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, dict):  # a cut's goal
        what = f"{value['weight_kg']:g} kg" if "weight_kg" in value else f"{value['body_fat_pct']:g} % body fat"
        return f"{what} by {value['date']}"
    if isinstance(value, (int, float)):
        number = f"{value:,}" if float(value).is_integer() and abs(value) >= 1000 else f"{value:g}"
        return number + unit
    return f"{value}{unit}"


def describe(key: str, before: Any, after: Any) -> str:
    """"Maintenance estimate: 2,536 → 2,400 kcal"."""
    unit = LABELS.get(key, ("", ""))[1]
    old = value_text(key, before)
    if unit and old.endswith(unit):
        old = old[: -len(unit)]
    return f"{label(key)}: {old} → {value_text(key, after)}"
