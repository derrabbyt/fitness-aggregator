"""Setting the MFP goal: once, read back once, never retried (ported from v1).

The goal is the base target: a rest day at the step goal (`targets.base_goal`).
Callers (an approved change, web Setup) pass a key naming the change:

    result = await mfp_goal.set_base_goal(db, api, now, why="...", source="coach")

`set_once` claims the key before sending (a `changes` row, what = "mfp_goal",
whose `after` holds the key and the outcome), so a second call with the same
key (double tap, restart) sends nothing and returns None. It calls the api's
`fitness_set_goal` tool exactly once and takes the api's own read-back
(`stored`, `matches`); only when that reply never arrived does it read the
goal itself (`fitness_get_goal`, once). It never raises for MFP or api
failures. The api's `call_tool` must send a write in one request, no retry.

Result `status`:
- "set": MFP shows the requested goal (±1 kcal/g), or the requested kcal with
  each macro within MFP's 5 %-of-calories rounding (`macros_rounded`).
- "not_set": the write was answered but MFP shows something else, or the api
  refused it before sending (`write` "not_sent").
- "uncertain": not read back, or no reply and MFP doesn't show it (yet).
"""

import datetime
import json
from typing import Any

from . import targets
from .db import Database

KEYS = ("kcal", "protein_g", "carbs_g", "fat_g")
API_KEYS = ("calories", "protein", "carbs", "fat")  # the api's spelling
TOLERANCE = 1  # kcal or g: MFP may round what it stores
MACRO_STEP_PCT = 5  # without premium MFP stores macros as a % split in these steps


async def set_base_goal(db: Database, api: Any, now: datetime.datetime, *, why: str | None = None,
                        source: str = "coach", proposal_id: int | None = None,
                        key: str | None = None) -> dict[str, Any] | None:
    """Set the MFP goal to today's base target, once per targets row (key
    "targets:<id>" unless given). None when already done or no goal exists."""
    today = now.date()
    goal = targets.base_goal(db, today)
    if goal is None:
        return None
    key = key or f"targets:{targets.targets_on(db, today)['id']}"
    return await set_once(db, api, key, goal, now, why=why, source=source, proposal_id=proposal_id)


async def set_once(db: Database, api: Any, key: str, goal: dict[str, Any], now: datetime.datetime, *,
                   why: str | None = None, source: str = "coach",
                   proposal_id: int | None = None) -> dict[str, Any] | None:
    """Set the MFP goal {kcal, protein_g, carbs_g, fat_g} for the change `key`,
    unless that key was already used (then None). See the module docstring."""
    requested = {k: round(goal[k]) for k in KEYS}
    at = now.isoformat(timespec="seconds")
    with db.transaction():
        if get(db, key) is not None:
            return None
        row_id = db.execute(
            "INSERT INTO changes (at, what, after, why, source, proposal_id) VALUES (?, 'mfp_goal', ?, ?, ?, ?)",
            (at, json.dumps({"key": key, "requested": requested, "status": "sending"}), why, source, proposal_id),
        ).lastrowid

    problems: list[str] = []
    try:
        reply = await api.call_tool("mfp", "fitness_set_goal", dict(zip(API_KEYS, requested.values())))
    except Exception as exc:  # noqa: BLE001 - the outcome is unknown; read back, never resend
        reply = None
        problems.append(f"no reply from the api ({_brief(exc)})")

    if reply is not None:
        write = reply.get("write") or "sent"
        stored = _goal(reply.get("stored"))
        if reply.get("error"):
            problems.append(str(reply["error"]))
        if write == "not_sent":
            status = "not_set"
        elif reply.get("matches") is True:
            status = "set"
        elif write == "sent" and rounded_match(stored, requested):
            status = "set"
        elif reply.get("matches") is False and write in ("sent", "rejected"):
            status = "not_set"
        else:
            status = "uncertain"  # not read back, or MFP never answered the write (it may still land)
    else:
        write = "no_reply"
        try:
            stored = _goal((await api.call_tool("mfp", "fitness_get_goal", {})).get("goal"))
        except Exception as exc:  # noqa: BLE001
            stored = None
            problems.append(f"reading it back failed ({_brief(exc)})")
        status = "set" if matches(stored, requested) or rounded_match(stored, requested) else "uncertain"

    result = {"key": key, "status": status, "write": write, "requested": requested, "stored": stored,
              "error": "; ".join(problems) or None,
              "macros_rounded": status == "set" and not matches(stored, requested)}
    db.execute("UPDATE changes SET after = ? WHERE id = ?", (json.dumps(result), row_id))
    return result


def get(db: Database, key: str) -> dict[str, Any] | None:
    """The goal write recorded for `key`, if any (status "sending" while in flight)."""
    row = db.one("SELECT after FROM changes WHERE what = 'mfp_goal' AND json_extract(after, '$.key') = ?", (key,))
    return json.loads(row["after"]) if row else None


def matches(stored: dict[str, float] | None, requested: dict[str, float]) -> bool:
    """Every value within ±TOLERANCE."""
    return stored is not None and all(abs(stored[k] - requested[k]) <= TOLERANCE for k in KEYS)


def rounded_match(stored: dict[str, float] | None, requested: dict[str, float]) -> bool:
    """Calories match (±TOLERANCE) and each macro is within MFP's rounding of
    a percentage split in MACRO_STEP_PCT steps of the calories."""
    if stored is None or abs(stored["kcal"] - requested["kcal"]) > TOLERANCE:
        return False
    step = requested["kcal"] * MACRO_STEP_PCT / 100
    return all(abs(stored[k] - requested[k]) * per_g <= step
               for k, per_g in (("protein_g", 4), ("carbs_g", 4), ("fat_g", 9)))


def describe(result: dict[str, Any]) -> str:
    """One line for the user about how the goal write went."""
    wanted = fmt(result["requested"])
    if result["status"] == "set" and result.get("macros_rounded"):
        return (f"🎯 MyFitnessPal now shows the new goal: {round(result['stored']['kcal']):,} kcal (macros rounded "
                f"to {MACRO_STEP_PCT} % steps: {fmt_macros(result['stored'])}).")
    if result["status"] == "set":
        return f"🎯 MyFitnessPal now shows the new goal: {fmt(result['stored'])}."
    why = f" ({result['error']})" if result["error"] else ""
    if result["write"] == "not_sent":
        return f"⚠️ MyFitnessPal goal not set, nothing sent{why}. Please set it by hand to {wanted}."
    if result["status"] == "not_set":
        shows = f"it still shows {fmt(result['stored'])}" if result["stored"] else "it shows no goal I can read"
        return f"⚠️ MyFitnessPal goal not set{why}: {shows}. Please set it by hand to {wanted}; I won't retry."
    return (f"⚠️ I couldn't check whether MyFitnessPal took the new goal{why}. Please check it shows {wanted} "
            "and set it by hand if not; I won't retry.")


def fmt(goal: dict[str, Any]) -> str:
    return f"{round(goal['kcal']):,} kcal · {fmt_macros(goal)}"


def fmt_macros(goal: dict[str, Any]) -> str:
    return f"P {round(goal['protein_g'])} g · C {round(goal['carbs_g'])} g · F {round(goal['fat_g'])} g"


def _goal(stored: dict[str, Any] | None) -> dict[str, float] | None:
    """The api's {calories, protein, carbs, fat} as {kcal, ...}; None if a value is missing."""
    if not stored or any(stored.get(k) is None for k in API_KEYS):
        return None
    return dict(zip(KEYS, (stored[k] for k in API_KEYS)))


def _brief(exc: Exception) -> str:
    return f"{type(exc).__name__}: {exc}"[:200]
