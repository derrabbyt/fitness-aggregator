"""Change any recorded value mid-phase (coach-control ticket 02).

`record_setup_value` during a phase (chat, and the web through the same tool)
lands here. The value is validated as at phase start (its schema; a cut's
values only in a cut). Then code computes the targets it gives from today
(`setup_targets.compute`):
- Nothing moves (logistics, photos, time goal, waist, block weeks, the step
  goal, a cut's end date, ...): applied directly from today, as before.
- Targets move (maintenance, starting calories or weight, maintenance
  includes activity, calibration, fat g/kg, the week-1 increase, a cut's
  level or goal): a proposal (`setup_change`, or `calibration_change` for
  calibration values alone) and a card with old -> new targets and the MFP
  goal, approve / reject. The ranges and the calorie rules are advice on
  it; only no room for carbs refuses it, returning the options instead. One
  tap applies the setup change, a targets row from today and the MFP goal
  write, once (`proposals.approve`). An older open card for the same values
  is replaced.
- A cut's level or goal recomputes the deficit (and so the band) as at the
  start, measured from today: a goal's rate from today and the current trend
  weight. With a level set, the level decides the deficit and a goal is
  shown against it (phase_setup schema).
"""

import datetime
import json
from typing import Any

from .. import body_fat, cut, phases, proposals, setup_targets
from ..ask import ToolError
from ..ports import Button
from . import phase_start
from .proposals import advice_lines

REPLACED = "↪️ Replaced by a newer change of the same value. Nothing changed from this one."


async def change_active_phase(coach, key: str, value: Any, now: datetime.datetime) -> dict[str, Any]:
    phase = phases.active(coach)
    if phase is None:
        raise ToolError("no phase setup is open and no phase is active; the user starts one with 'start reverse'")
    today = now.date()
    problems = phase_start.validate_value(coach, phase["phase_id"], key, value, ranges=False)
    if problems:
        raise ToolError(f"{key}: " + "; ".join(problems))
    setup = setup_targets.with_values(phase["setup"], {key: value})
    plan = _cut_plan(coach, phase, setup, key, today)
    problems = coach.skills.errors(setup, "phase_setup")
    if problems:
        raise ToolError(f"{key}: " + "; ".join(problems))
    old = phases.flat_setup(phase["setup"])
    changed = {k: v for k, v in phases.flat_setup(setup).items() if k not in old or old[k] != v}
    changed.setdefault(key, value)
    current = phases.targets(coach, today)
    new = setup_targets.compute(coach, phase, current, setup, today)["targets"] if current else None
    # calibration values set what each session day counts, so they move day targets even when the average doesn't
    moving = new is not None and (any(k in phases.CALIBRATION_KEYS for k in changed)
                                  or setup_targets.moved(coach, phase, current, new, today))
    if not moving:
        return _apply_directly(coach, phase, setup, changed, now)
    kind = "calibration_change" if all(k in phases.CALIBRATION_KEYS for k in changed) else "setup_change"
    reason = "You asked: " + "; ".join(setup_targets.describe(k, old.get(k), v) for k, v in changed.items()) + "."
    try:
        result = proposals.propose(coach, {"type": kind, "new_values": changed, "reason": reason,
                                           "source": "user_request"}, now)
    except proposals.ProposalError as exc:
        raise ToolError(str(exc)) from exc
    if result.get("referenced"):
        return {"proposal": result, "note": "this change is already waiting on its card for the user's tap"}
    if result["status"] != "open":
        hard = [d["text"] for d in result["guardrail"]["details"] if d["violation"] in proposals.HARD]
        return {"applied": False, "problem": " ".join(hard), "options": result.get("options", []),
                "note": "nothing changed: offer the options and record the user's choice"}
    _replace_older(coach, phase, result, now)
    send_card(coach, result, phase, current, new, plan, old)
    return {"proposal": result, "card_sent": True,
            "targets": {"before": _summary(current), "after": _summary(new)},
            "note": "nothing changes until the user taps Approve on the card (it applies from that day)"}


def _cut_plan(coach, phase, setup: dict[str, Any], key: str, today: datetime.date) -> dict[str, Any] | None:
    """A cut's level or goal: the deficit (stored in the setup) as at the
    start, measured from today. Fills a body-fat goal's current body fat
    from the latest estimate."""
    if phase["phase_id"] != cut.PHASE_ID or key not in ("cut_level", "goal"):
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
        raise ToolError(f"{key}: {exc}") from exc
    setup["deficit_kcal"] = plan["deficit_kcal"]
    return plan


def _apply_directly(coach, phase, setup: dict[str, Any], changed: dict[str, Any],
                    now: datetime.datetime) -> dict[str, Any]:
    with coach.db.transaction():
        coach.db.execute("UPDATE phases SET setup = ? WHERE id = ?", (json.dumps(setup), phase["id"]))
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
            done = coach.db.execute("UPDATE proposals SET status = 'superseded', decided_at = ? WHERE id = ?"
                                    " AND status = 'open'", (now.isoformat(timespec="seconds"), p["id"])).rowcount
            if done:
                proposals.close_cards(coach, p["id"], REPLACED)


def _summary(t: dict[str, Any]) -> dict[str, Any]:
    return {"avg_daily_target_kcal": round(t["avg_daily_target_kcal"]),
            "base_maintenance_kcal": round(t["base_maintenance_kcal"]), "surplus_kcal": round(t["surplus_kcal"]),
            "mfp_goal": t["mfp_goal"]}


def send_card(coach, result: dict[str, Any], phase, current, new, plan, old: dict[str, Any]) -> None:
    ref = f"proposal:{result['id']}"
    lines = ["Setup change, from the day you approve it:"]
    lines += [f"- {setup_targets.describe(k, old.get(k), v)}" for k, v in result["new_values"].items()]
    lines += phase_start._cut_lines(plan)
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
