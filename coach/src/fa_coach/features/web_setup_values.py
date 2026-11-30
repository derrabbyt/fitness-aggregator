"""Setup › Phase & targets: the phase's recorded values (coach-control
ticket 09), part `values` of `setup/phase-targets`.

Every value the phase was set up with can change any time from the web, as
in chat: `setup/phase-value {key, value}` runs `record_setup_value`, so one
that can move targets (`setup_targets.MOVES_TARGETS`) becomes its card in
Telegram and the page answers "sent to Telegram for your tap"; the others
(time goal, training block, photos, a cut's end date) apply from today. A
value outside its sensible range is the user's call: the answer carries the
coach's advice. Calibration has its own section (Activity values), logistics
theirs (Messaging), the step goal its row. A cut's goal (kind `goal`) is
{weight_kg, date}, {body_fat_pct, date} or null, as in chat. Each value with
a change since the phase start shows its undo
(`setup/revert`, `setup_undo.undo_of`); open cards of setup changes are
listed as `pending`.
"""

import datetime
from typing import Any

from .. import cut, phases, proposals, setup_targets, views
from ..registry import registry
from . import setup_undo, web_setup

# The values listed, in order; with the input step the page offers for numbers.
KEYS = {"maintenance_estimate_kcal": 10, "maintenance_includes_activity": None, "starting_calories_kcal": 10,
        "week1_increase_kcal": 10, "starting_trend_weight_kg": 0.1, "fat_g_per_kg_start": 0.05,
        "cut_level": None, "goal": None, "end_date": None, "time_goal_weeks": 1, "block_weeks": 1,
        "photos_enabled": None}


@registry.view_part("setup/phase-targets", "values", schema="web_setup_values", order=10)
def values(coach, query: dict[str, str], now: datetime.datetime) -> dict[str, Any]:
    phase = phases.active(coach)
    if phase is None:
        return {"editable": False, "items": [], "pending": []}
    editable = web_setup.editable(coach)
    return {
        "editable": editable,
        "items": [_item(coach, phase, key, editable) for key in _keys(coach, phase)],
        "pending": [{"id": p["id"], "change": proposals.describe_change(p), "created_at": p["created_at"]}
                    for p in proposals.open_proposals(coach, phase) if p["type"] == "setup_change"],
    }


@registry.web_command("setup/phase-value")
async def set_value(coach, body: dict[str, Any], now: datetime.datetime) -> dict[str, Any]:
    """{key, value}: one phase value, as chat records it. Returns {outcome
    (status applied | sent | waiting, message, proposal_id?), section (the
    Phase & targets view)}."""
    web_setup.require_editable(coach)
    key = views.field(body, "key")
    if key not in _keys(coach, phases.active(coach)):
        raise views.WebError(400, f"{key!r} isn't a phase value here.")
    outcome = await web_setup.record(coach, key, views.field(body, "value"), now)
    return {"outcome": outcome, "section": views.render(coach, "setup/phase-targets", {}, now)}


def _keys(coach, phase: dict[str, Any]) -> list[str]:
    """The phase's values: those its setup has, the optional ones, a cut's own."""
    recorded = phases.flat_setup(phase["setup"])
    is_cut = phase["phase_id"] == cut.PHASE_ID
    increase = coach.skills.params(phase["phase_id"])["start"].get("week1_increase_kcal") is not None
    out = []
    for key in KEYS:
        if key in cut.SETUP_KEYS:
            wanted = is_cut
        elif key == "week1_increase_kcal":
            wanted = increase
        else:
            wanted = key in recorded or key in ("maintenance_includes_activity", "time_goal_weeks", "block_weeks")
        if wanted:
            out.append(key)
    return out


def _item(coach, phase: dict[str, Any], key: str, editable: bool) -> dict[str, Any]:
    recorded = phases.flat_setup(phase["setup"])
    value = recorded[key] if key in recorded else setup_undo.default_of(coach, phase["phase_id"], key)
    rule = coach.skills.schema("phase_setup")["properties"][key]
    unit = setup_targets.LABELS.get(key, ("", ""))[1].strip()
    item: dict[str, Any] = {"key": key, "label": setup_targets.label(key), "kind": _kind(key, rule), "value": value,
                            "text": setup_targets.value_text(key, value), "unit": unit}
    if item["kind"] == "number":  # the hard limits only: a sensible range is advice in the answer
        for name, fields in (("min", ("minimum", "exclusiveMinimum")), ("max", ("maximum",))):
            limit = next((rule[f] for f in fields if f in rule), None)
            if limit is not None:
                item[name] = limit
        item["step"] = KEYS[key]
    if item["kind"] == "choice":
        item["options"] = [o for o in rule["enum"] if o is not None]
    item["moves_targets"] = key in setup_targets.MOVES_TARGETS  # the page offers "Propose"
    item["editable"] = editable
    item["undo"] = setup_undo.undo_of(coach, key, phase)
    return item


def _kind(key: str, rule: dict[str, Any]) -> str:
    if key == "goal":  # a cut's goal: a weight or a body fat, and a date
        return "goal"
    if "enum" in rule:
        return "choice"
    types = rule.get("type")
    types = types if isinstance(types, list) else [types]
    if "boolean" in types:
        return "boolean"
    if rule.get("format") == "date":
        return "date"
    return "number"
