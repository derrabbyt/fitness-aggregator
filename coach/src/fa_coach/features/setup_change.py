"""Change any recorded value mid-phase (coach-control ticket 02).

`record_setup_value` during a phase (chat, and the web through the same tool)
lands here. The value is validated as at phase start: only its type and what
the math needs are hard (the phase_setup schema; a cut's values only in a
cut); a sensible range it misses is advice (`setup_advice`), never a refusal.
Then:
- A value that can't move targets (not in `setup_targets.MOVES_TARGETS`:
  logistics, photos, time goal, waist, block weeks, the step goal, a cut's
  end date): applied directly from today, with the advice in the result.
- One that can: code computes the targets it gives from today
  (`setup_targets.compute`). Without targets in force to compute from, it
  fails closed: nothing is recorded (CLAUDE.md: targets only after a tap).
  When nothing moves it applies directly; else a proposal (`setup_change`,
  or `calibration_change` for calibration values alone) and a card with old
  -> new targets and the MFP goal, approve / reject. The ranges and the
  calorie rules are advice on it; only no room for carbs refuses it,
  returning the options instead. One tap applies the setup change, a
  targets row from today and the MFP goal write, once (`proposals.approve`).
  An older open card for the same values is replaced.
- A cut's level or goal recomputes the deficit (and so the band) as at the
  start, measured from today: a goal's rate from today and the current trend
  weight. The latest thing the user said wins: a goal clears the level, so
  the goal drives the deficit (even past the cut's maximum: advice); a level
  set later decides again, the goal shown against it.
- `change_values(coach, phase, values, now, why)`: the same for several
  values as one change (`setup_undo` reverts a change's values together).
"""

import datetime
import json
from typing import Any

from .. import body_fat, cut, phases, proposals, setup_advice, setup_targets
from ..ask import ToolError
from ..ports import Button
from . import phase_start
from .proposals import advice_lines

REPLACED = "↪️ Replaced by a newer change of the same value. Nothing changed from this one."


NO_TARGETS = ("{keys}: no targets are in force today to compute the change from, so nothing was recorded "
              "(a value that can move targets applies only through a card the user taps)")


async def change_active_phase(coach, key: str, value: Any, now: datetime.datetime) -> dict[str, Any]:
    phase = phases.active(coach)
    if phase is None:
        raise ToolError("no phase setup is open and no phase is active; the user starts one with 'start reverse'")
    problems = phase_start.validate_value(coach, phase["phase_id"], key, value)
    if problems:
        raise ToolError(f"{key}: " + "; ".join(problems))
    values = {key: value}
    if key == "goal" and value is not None and phase["setup"].get("cut_level") is not None:
        values["cut_level"] = None  # the latest thing the user said wins: the goal decides the deficit
    return await change_values(coach, phase, values, now)


async def change_values(coach, phase: dict[str, Any], values: dict[str, Any], now: datetime.datetime,
                        why: str = "You asked") -> dict[str, Any]:
    """`values` (validated `phases.flat_setup` keys) as one change of the
    active phase from today: applied directly, or a card (see the module)."""
    today = now.date()
    names = ", ".join(values)
    setup = phases.with_setup_values(phase["setup"], values)
    plan = _cut_plan(coach, phase, setup, values, today)
    problems = coach.skills.errors(setup, "phase_setup")
    if problems:
        raise ToolError(f"{names}: " + "; ".join(problems))
    old = phases.flat_setup(phase["setup"])
    changed = {k: v for k, v in phases.flat_setup(setup).items() if k not in old or old[k] != v}
    for k, v in values.items():
        changed.setdefault(k, v)
    advice = setup_advice.advice(coach.skills, phase["phase_id"], changed)
    if not setup_targets.can_move(changed):
        return phase_start.with_advice(_apply_directly(coach, phase, setup, changed, now), advice)
    current = phases.targets(coach, today)
    if current is None:  # fail closed: never apply a target-moving value without its card
        raise ToolError(NO_TARGETS.format(keys=names))
    new = setup_targets.compute(coach, phase, current, setup, today)["targets"]
    # calibration values set what each session day counts, so they move day targets even when the average doesn't
    calibration = any(k in phases.CALIBRATION_KEYS for k in changed)
    if not (calibration or setup_targets.moved(coach, phase, current, new, today)):
        return phase_start.with_advice(_apply_directly(coach, phase, setup, changed, now), advice)
    kind = "calibration_change" if all(k in phases.CALIBRATION_KEYS for k in changed) else "setup_change"
    reason = f"{why}: " + "; ".join(setup_targets.describe(k, old.get(k), v) for k, v in changed.items()) + "."
    try:
        result = proposals.propose(coach, {"type": kind, "new_values": changed, "reason": reason,
                                           "source": "user_request"}, now)
    except proposals.ProposalError as exc:
        raise ToolError(str(exc)) from exc
    if result.get("referenced"):
        return {"proposal": result, "note": "this change is already waiting on its card for the user's tap"}
    if result["status"] != "open":
        hard = [d["text"] for d in result["guardrail"]["details"] if d["violation"] in proposals.BLOCKS_USER_REQUESTS]
        return {"applied": False, "problem": " ".join(hard), "options": result.get("options", []),
                "note": "nothing changed: offer the options and record the user's choice"}
    _replace_older(coach, phase, result, now)
    send_card(coach, result, phase, current, new, plan, old)
    return {"proposal": result, "card_sent": True,
            "targets": {"before": _summary(current), "after": _summary(new)},
            "note": "nothing changes until the user taps Approve on the card (it applies from that day)"}


def _cut_plan(coach, phase, setup: dict[str, Any], values: dict[str, Any],
              today: datetime.date) -> dict[str, Any] | None:
    """A cut's level or goal: the deficit (stored in the setup) as at the
    start, measured from today. Fills a body-fat goal's current body fat
    from the latest estimate."""
    if phase["phase_id"] != cut.PHASE_ID or not {"cut_level", "goal"} & set(values):
        return None
    goal = setup.get("goal")
    if isinstance(goal, dict) and "body_fat_pct" in goal and "current_body_fat_pct" not in goal:
        latest = body_fat.latest(coach, today)
        if latest is None:
            raise ToolError("goal: current_body_fat_pct is needed (there is no body-fat estimate yet); "
                            "ask the user for their current body fat")
        setup["goal"] = {**goal, "current_body_fat_pct": latest["pct"]}
    weight = phases.trend_weight(coach, today) or setup["starting_trend_weight_kg"]
    try:
        plan = cut.plan(coach.skills.params(phase["phase_id"]),
                        {**setup, "start_date": today.isoformat(), "starting_trend_weight_kg": weight})
    except ValueError as exc:
        raise ToolError(f"{', '.join(values)}: {exc}") from exc
    setup["deficit_kcal"] = plan["deficit_kcal"]
    return plan


def _apply_directly(coach, phase, setup: dict[str, Any], changed: dict[str, Any],
                    now: datetime.datetime) -> dict[str, Any]:
    with coach.db.transaction():
        phases.store_setup(coach, phase["id"], setup)
        # from today on; earlier days keep the value they had (phases.params_on)
        phases.record_setup_change(coach, phase["id"], changed, valid_from=now.date(),
                                   source=phases.SETUP_VALUE_SOURCE, now=now)
    return {"updated": changed, "phase_id": phase["phase_id"], "applies_from": now.date().isoformat()}


def _replace_older(coach, phase, result: dict[str, Any], now: datetime.datetime) -> None:
    """Older open cards of the user's own setup changes for the same values are superseded."""
    keys = set(result["new_values"])
    for p in proposals.open_proposals(coach, phase):
        if (p["id"] != result["id"] and p["source"] in proposals.USER_SOURCES and p["new_values"]
                and keys & set(p["new_values"])):
            if proposals.supersede(coach, p["id"], now):
                proposals.close_cards(coach, p["id"], REPLACED)


def _summary(t: dict[str, Any]) -> dict[str, Any]:
    return {"avg_daily_target_kcal": round(t["avg_daily_target_kcal"]),
            "base_maintenance_kcal": round(t["base_maintenance_kcal"]), "surplus_kcal": round(t["surplus_kcal"]),
            "mfp_goal": t["mfp_goal"]}


def send_card(coach, result: dict[str, Any], phase, current, new, plan, old: dict[str, Any]) -> None:
    ref = f"proposal:{result['id']}"
    lines = ["Setup change, from the day you approve it:"]
    lines += [f"- {setup_targets.describe(k, old.get(k), v)}" for k, v in result["new_values"].items()]
    lines += phase_start.cut_lines(plan)
    for label, field in (("Average daily target", "avg_daily_target_kcal"),
                         ("Base maintenance", "base_maintenance_kcal"), ("Surplus", "surplus_kcal")):
        was, now = round(current[field]), round(new[field])
        if was != now or field == "avg_daily_target_kcal":
            lines.append(f"{label}: {was:,} → {now:,} kcal")
    goal, was_goal = new["mfp_goal"], current["mfp_goal"]
    lines.append(f"MyFitnessPal goal: {round(was_goal['kcal']):,} → {goal['kcal']:,} kcal (P {goal['protein_g']} g · "
                 f"C {goal['carbs_g']} g · F {goal['fat_g']} g), a rest day; activity comes on top"
                 + (" (set once when you approve)." if goal != was_goal else "."))
    text = "\n".join(lines) + advice_lines(result) + "\n\nNothing changes until you tap Approve."
    buttons = ((Button("✅ Approve", "approve_proposal", result["id"]),
                Button("❌ Reject", "reject_proposal", result["id"])),)
    coach.say(text, buttons, ref=ref)
    proposals.add_card(coach, result["id"], ref, text)
