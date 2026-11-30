"""Undo a setup change (coach-control ticket 03): `revert_setup_value` takes
the active phase's latest change of one setup value back to the value before.

- A change applied directly (`record_setup_value` during the phase: source
  `setup_value`, no ref) is deleted from `setup_changes`, and `phases.setup`
  gets the value before (the key is removed if the phase had none). Days
  since the change read the value before again (`phases.params_on`). These
  values don't move targets, so no tap is needed.
- A change that came with new targets (an approved calibration or setup
  change proposal: another source or a ref) is not deleted: going back moves
  targets too, so the value before is recorded again through
  `record_setup_value`, which handles a target-moving value the way it does
  any other change.
- A value still as set at phase start has nothing to revert.

Web: `setup/revert {key}` runs the same tool.
"""

import datetime
import json
from typing import Any

from .. import phases, setup_targets, views
from ..ask import ToolError
from ..registry import registry
from . import phase_start, web_setup

MISSING = object()


@registry.tool(
    "revert_setup_value",
    "Undo the latest change of one setup value of the active phase when the user says so (\"keep the old reminder "
    "time\"): back to the value it had before. A change made by record_setup_value is simply removed (no tap); one "
    "that came with new targets is recorded back like a new change. Returns `reverted` (the value undone) and "
    "`back_to`. Refused when the value is still as set at phase start.",
    {
        "type": "object",
        "properties": {"key": {"enum": list(phase_start.KEYS)}},
        "required": ["key"],
        "additionalProperties": False,
    },
)
async def revert_setup_value(coach, args: dict[str, Any], now: datetime.datetime) -> dict[str, Any]:
    key = args["key"]
    if phases.open_setup(coach) is not None:
        raise ToolError("a phase setup is open: record the value again with record_setup_value")
    phase = phases.active(coach)
    if phase is None:
        raise ToolError("no phase is active")
    found = _latest(coach, phase, key)
    if found is None:
        raise ToolError(f"{key} has no change to revert: it is as set at phase start")
    last, previous = found
    reverted = json.loads(last["value"])
    if _needs_tap(last):
        if previous is MISSING:
            raise ToolError(f"{key} had no value before this change")
        result = await phase_start.record_setup_value(coach, {"key": key, "value": previous}, now)
        return {**result, "reverted": reverted, "back_to": previous}
    with coach.db.transaction():
        coach.db.execute("DELETE FROM setup_changes WHERE id = ?", (last["id"],))
        coach.db.execute("UPDATE phases SET setup = ? WHERE id = ?",
                         (json.dumps(_with(phase["setup"], key, previous)), phase["id"]))
    return {"key": key, "reverted": reverted, "back_to": None if previous is MISSING else previous,
            "phase_id": phase["phase_id"]}


def undo_of(coach, key: str, phase: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """What `revert_setup_value` would do for `key` now, for the web's undo
    buttons (ticket 09): {valid_from (of the change it undoes), back_to (the
    value after the undo; the phase's default when the key had none before),
    back_to_text, needs_tap (it goes back through a card)}. None when there
    is nothing to undo."""
    phase = phase or phases.active(coach)
    if phase is None or phases.open_setup(coach) is not None:
        return None
    found = _latest(coach, phase, key)
    if found is None:
        return None
    last, previous = found
    needs_tap = _needs_tap(last)
    if previous is not MISSING:
        back_to, text = previous, setup_targets.value_text(key, previous)
    elif needs_tap:
        return None
    else:
        back_to = default_of(coach, phase["phase_id"], key)
        text = f"{setup_targets.value_text(key, back_to)} (default)" if back_to is not None else "not set"
    return {"valid_from": last["valid_from"], "back_to": back_to, "back_to_text": text, "needs_tap": needs_tap}


# where a setup value's default lives in the phase's params (when the setup leaves the value out)
_DEFAULTS = {"step_goal": ("steps", "step_goal"), "block_weeks": ("reviews", "block_weeks"),
             "photos_enabled": ("measurements", "photos_enabled"),
             "fat_g_per_kg_start": ("macros", "fat_g_per_kg_start"),
             "logistics.weekly_checkin": ("messaging", "weekly_checkin"),
             "logistics.evening_reminder_time": ("messaging", "evening_reminder_time"),
             "logistics.soft_floor_min_days": ("activity", "soft_floor_min_days"),
             **{k: ("activity", k) for k in phases.CALIBRATION_KEYS}}


def default_of(coach, phase_id: str, key: str) -> Any:
    """The value `key` has when the setup leaves it out (None when there is none)."""
    if key == "maintenance_includes_activity":
        return coach.skills.schema("phase_setup")["properties"][key].get("default")
    if key not in _DEFAULTS:
        return None
    value: Any = coach.skills.params(phase_id)
    for part in _DEFAULTS[key]:
        value = value.get(part) if isinstance(value, dict) else None
    return value


def _latest(coach, phase: dict[str, Any], key: str) -> tuple[Any, Any] | None:
    """The latest change of `key` since the phase start and the value before
    it (MISSING when the key had none); None while the value is as set at
    the start."""
    rows = coach.db.all("SELECT id, value, valid_from, source, ref FROM setup_changes"
                        " WHERE phase_row_id = ? AND key = ? ORDER BY valid_from, id", (phase["id"], key))
    if not rows or rows[-1]["source"] == phases.PHASE_START_SOURCE:
        return None
    return rows[-1], (json.loads(rows[-2]["value"]) if len(rows) > 1 else MISSING)


def _needs_tap(row) -> bool:
    """A change that came with new targets (an approved card) goes back through a card too."""
    return row["source"] != phases.SETUP_VALUE_SOURCE or row["ref"] is not None


def _with(setup: dict[str, Any], key: str, value: Any) -> dict[str, Any]:
    """`setup` with `key` set to `value`, or removed for MISSING."""
    out = json.loads(json.dumps(setup))
    group, field = (out.setdefault("logistics", {}), key.split(".", 1)[1]) if key.startswith("logistics.") \
        else (out, key)
    if value is MISSING:
        group.pop(field, None)
    else:
        group[field] = value
    return out


@registry.web_command("setup/revert")
async def revert(coach, body: dict[str, Any], now: datetime.datetime) -> Any:
    """{key}: the latest change of that setup value undone, like chat. The
    tool's result plus `outcome` {status: applied | sent | waiting, message}
    for the page: a change that came with new targets goes back through a
    card in Telegram."""
    web_setup.require_editable(coach)
    key = views.field(body, "key")
    before = undo_of(coach, key) if isinstance(key, str) else None
    result = await views.run_tool(coach, "revert_setup_value", {"key": key}, now)
    done = f"Undone. Back to {before['back_to_text']}." if before else "Undone."
    return {**result, "outcome": web_setup.outcome(result, done)}
