"""Undo a setup change (coach-control ticket 03, review fixes):
`revert_setup_value` takes the active phase's latest change of one setup
value back to the value before, from today. Days the change covered keep it.

- The value before is the previous `setup_changes` row of the key, or, when
  the phase had none (an optional value first set mid-phase), the phase's
  default (`default_of`: the params', or none).
- A change applied directly (`record_setup_value` during the phase: source
  `setup_value`, no ref) moves no targets, so it goes back without a tap:
  made today, its row is simply removed; made earlier, the value before is
  recorded from today (a new row; the earlier row keeps covering its days).
- A change that came with new targets (an approved calibration or setup
  change proposal: another source or a ref) goes back like any other change
  of those values: through `setup_change.change_values`, so a card and the
  user's tap. Every value that change recorded goes back together (a cut's
  goal and the level it cleared; the deficit is recomputed).
- A value still as set at phase start has nothing to revert.

Web: `setup/revert {key}` runs the same tool; `undo_of` says what it would do.
"""

import datetime
from typing import Any

from .. import phases, setup_targets, views
from ..ask import ToolError
from ..registry import registry
from . import phase_start, setup_change, web_setup

UNSET = phases.UNSET


@registry.tool(
    "revert_setup_value",
    "Undo the latest change of one setup value of the active phase when the user says so (\"keep the old reminder "
    "time\"): back to the value it had before (the phase's default when it had none), from today; days the change "
    "covered keep it. A change made by record_setup_value is undone directly (no tap); one that came with new "
    "targets goes back through a card like a new change. Returns `reverted` (the value undone) and `back_to`. "
    "Refused when the value is still as set at phase start.",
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
    back_to = _back_to(coach, phase, key, previous)
    if _needs_tap(last):
        values = {k: _back_to(coach, phase, k, _previous(coach, phase, k, last))
                  for k in phases.changed_together(coach, phase["id"], last["source"], last["ref"])
                  if k != "deficit_kcal"}  # code derives it again from the level or goal
        result = await setup_change.change_values(coach, phase, {key: back_to, **values}, now, why="Undo")
        return {**result, "reverted": last["value"], "back_to": back_to}
    today = now.date()
    with coach.db.transaction():
        if last["valid_from"] == today.isoformat():  # made today: simply removed
            phases.delete_setup_change(coach, last["id"])
            phases.store_setup(coach, phase["id"], phases.with_setup_values(phase["setup"], {key: previous}))
        else:  # from today; the days the change covered keep it
            phases.record_setup_change(coach, phase["id"], {key: back_to}, valid_from=today,
                                       source=phases.SETUP_VALUE_SOURCE, now=now)
            phases.store_setup(coach, phase["id"], phases.with_setup_values(phase["setup"], {key: back_to}))
    return {"key": key, "reverted": last["value"], "back_to": back_to, "phase_id": phase["phase_id"],
            "applies_from": today.isoformat()}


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
    back_to = _back_to(coach, phase, key, previous)
    if previous is not UNSET:
        text = setup_targets.value_text(key, back_to)
    else:
        text = f"{setup_targets.value_text(key, back_to)} (default)" if back_to is not None else "not set"
    return {"valid_from": last["valid_from"], "back_to": back_to, "back_to_text": text, "needs_tap": _needs_tap(last)}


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


def _latest(coach, phase: dict[str, Any], key: str) -> tuple[dict[str, Any], Any] | None:
    """The latest change of `key` since the phase start and the value before
    it (UNSET when the key had none); None while the value is as set at
    the start."""
    rows = phases.setup_history(coach, phase["id"], key)
    if not rows or rows[-1]["source"] == phases.PHASE_START_SOURCE:
        return None
    return rows[-1], (rows[-2]["value"] if len(rows) > 1 else UNSET)


def _previous(coach, phase: dict[str, Any], key: str, change: dict[str, Any]) -> Any:
    """`key`'s value before `change` (a row of the same change, or UNSET)."""
    rows = [r for r in phases.setup_history(coach, phase["id"], key)
            if (r["valid_from"], r["id"]) < (change["valid_from"], change["id"])
            and not (r["source"] == change["source"] and r["ref"] == change["ref"])]
    return rows[-1]["value"] if rows else UNSET


def _back_to(coach, phase: dict[str, Any], key: str, previous: Any) -> Any:
    return default_of(coach, phase["phase_id"], key) if previous is UNSET else previous


def _needs_tap(row: dict[str, Any]) -> bool:
    """A change that came with new targets (an approved card) goes back through a card too."""
    return row["source"] != phases.SETUP_VALUE_SOURCE or row["ref"] is not None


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
