"""Setup › Activity values (coach-web ticket 10): the run discount and the kcal
counted per wrestling and per lifting session. These are calibration values:
a change from the web (`setup/activity` {values}, one value at a time) runs
chat's `record_setup_value` (coach-control 09), so it becomes the same card
as in chat, with old -> new targets and the MyFitnessPal goal, approve /
reject in Telegram; nothing changes until the user taps Approve there. What
can't apply at all (a value the setup schema refuses, no room for carbs) is
refused with its reason. `undo` names the values changed since the phase
start (`setup/revert`, also through a card: they came with new targets).
"""

import datetime
from typing import Any

from .. import phases, proposals, views
from ..registry import registry
from . import setup_undo, web_setup

KEYS = phases.CALIBRATION_KEYS


@registry.view_part("setup", "activity", schema="web_setup_summary", order=20)
def summary(coach, query: dict[str, str], now: datetime.datetime) -> dict[str, Any]:
    a = phases.params(coach)["activity"]
    run, wrestling, lifting = (a.get(k) for k in KEYS)
    parts = [
        f"Runs {round(run * 100)} %" if run is not None else "Runs not set",
        f"wrestling {wrestling:,g} kcal" if wrestling is not None else "wrestling not set",
        f"lifting {lifting:,g} kcal" if lifting is not None else "lifting not set",
    ]
    pending = _pending(coach)
    return {"summary": " · ".join(parts) + (" · change waiting in Telegram" if pending else "")}


@registry.view("setup/activity", schema="web_setup_activity")
def activity(coach, query: dict[str, str], now: datetime.datetime) -> dict[str, Any]:
    a = phases.params(coach)["activity"]
    return {
        "editable": web_setup.editable(coach),
        "values": {k: {"value": a.get(k), **web_setup.setup_range(coach, k)} for k in KEYS},
        "pending": [_short(p) for p in _pending(coach)],
        "undo": {k: u for k in KEYS if (u := setup_undo.undo_of(coach, k)) is not None},
    }


@registry.web_command("setup/activity")
async def set_activity(coach, body: dict[str, Any], now: datetime.datetime) -> dict[str, Any]:
    """{values: {run_kcal_discount | wrestling_kcal_per_session |
    lifting_kcal_per_session: number}}: the one changed value, recorded as
    chat does (its card goes to Telegram). Returns {outcome (status, message,
    proposal_id?), proposal (the card's proposal with `referenced`, or null),
    section}."""
    web_setup.require_editable(coach)
    values = views.field(body, "values")
    if not isinstance(values, dict) or not values:
        raise views.WebError(400, "values must name at least one activity value.")
    unknown = [k for k in values if k not in KEYS]
    if unknown:
        raise views.WebError(400, f"{unknown[0]} isn't a calibration value ({', '.join(KEYS)}).")
    current = phases.params(coach)["activity"]
    changed = {k: v for k, v in values.items() if current.get(k) != v}
    if not changed:
        raise views.WebError(400, "Those are the current values; nothing to change.")
    if len(changed) > 1:
        raise views.WebError(400, "Change one value at a time.")
    [(key, value)] = changed.items()
    outcome = await web_setup.record(coach, key, value, now)
    stored = proposals.get(coach, outcome["proposal_id"]) if "proposal_id" in outcome else None
    proposal = None if stored is None else {**_short(stored), "referenced": outcome["status"] == "waiting"}
    return {"outcome": outcome, "proposal": proposal, "section": activity(coach, {}, now)}


def _pending(coach) -> list[dict[str, Any]]:
    return [p for p in proposals.open_proposals(coach) if p["type"] == "calibration_change"]


def _short(p: dict[str, Any]) -> dict[str, Any]:
    return {"id": p["id"], "new_values": p["new_values"], "created_at": p["created_at"],
            "change": proposals.describe_change(p)}
