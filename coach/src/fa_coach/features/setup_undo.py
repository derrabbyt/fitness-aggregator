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

from .. import phases, views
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
    rows = coach.db.all("SELECT id, value, source, ref FROM setup_changes WHERE phase_row_id = ? AND key = ?"
                        " ORDER BY valid_from, id", (phase["id"], key))
    if not rows or rows[-1]["source"] == phases.PHASE_START_SOURCE:
        raise ToolError(f"{key} has no change to revert: it is as set at phase start")
    last, before = rows[-1], rows[:-1]
    reverted = json.loads(last["value"])
    previous = json.loads(before[-1]["value"]) if before else MISSING
    if last["source"] != phases.SETUP_VALUE_SOURCE or last["ref"] is not None:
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
    """{key}: the latest change of that setup value undone, like chat."""
    web_setup.require_editable(coach)
    return await views.run_tool(coach, "revert_setup_value", {"key": views.field(body, "key")}, now)
