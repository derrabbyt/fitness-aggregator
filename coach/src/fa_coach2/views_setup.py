"""The web page's Setup: one view with everything the tab shows, and the
commands that change it. Kept small on purpose (spec Decision 15): most
changes go through the coach or an agent on the repo.

    GET  /api/coach/setup                   setup(db, query, now)
    POST /api/coach/setup/targets           {changes: {base_kcal: 2400, ...}}
    POST /api/coach/setup/phase             {kind, start_date, goal_rate_kg_week?, note?}
    POST /api/coach/setup/phase/end         {end_date?}
    POST /api/coach/setup/training-plan     {text}
    POST /api/coach/setup/notes/add         {text}
    POST /api/coach/setup/notes/edit        {id, text}
    POST /api/coach/setup/notes/delete      {id}
    POST /api/coach/setup/profile           {key, value}   (empty value removes the key)
    POST /api/coach/setup/measurements/add  {date, kind, value}
    POST /api/coach/setup/messages          {daily?: bool, weekly?: bool}   (switch them on/off)

Web edits are the user's own, so they apply directly and land in `changes`
with source "web". Each command returns the updated `setup` view; the
targets command also writes the MFP goal when base_kcal or the macros
changed (the view then carries `mfp_goal`: {status, message}).
"""

import datetime
import json
import os
from typing import Any

from . import mfp_goal, targets
from .config import Settings
from .data import WebError
from .db import Database

WHY = "set on the web page"
CHANGES_SHOWN = 30
MEASUREMENT_KINDS = ("waist_cm", "body_fat_pct")
GOAL_FIELDS = ("base_kcal", "protein_g_per_kg", "fat_g_per_kg")  # the ones the MFP goal follows


# --- the view ------------------------------------------------------------------------


def setup(db: Database, query: dict[str, str], now: datetime.datetime) -> dict[str, Any]:
    today = now.date()
    now_in_force = targets.current(db, today)
    phase = now_in_force["phase"]
    if phase is not None:
        start = datetime.date.fromisoformat(phase["start_date"])
        phase = {k: phase[k] for k in ("id", "kind", "start_date", "end_date", "goal_rate_kg_week", "note")}
        phase["week"] = (today - start).days // 7 + 1 if start <= today else None
    t = now_in_force["targets"]
    plan = db.one("SELECT text, created_at FROM training_plan ORDER BY id DESC LIMIT 1")
    return {
        "today": today.isoformat(),
        "phase": phase,
        "phase_kinds": list(targets.PHASE_KINDS),
        "targets": {k: t[k] for k in ("valid_from", *targets.TARGET_FIELDS)} if t else None,
        "training_plan": {"text": plan["text"], "updated_at": plan["created_at"]} if plan else None,
        "notes": [dict(r) for r in db.all("SELECT id, text, created_at, updated_at FROM notes ORDER BY id DESC")],
        "profile": [dict(r) for r in db.all("SELECT key, value, updated_at FROM profile ORDER BY key")],
        "measurements": [dict(r) for r in db.all(
            "SELECT id, date, kind, value, source FROM measurements ORDER BY date DESC, id DESC")],
        "measurement_kinds": list(MEASUREMENT_KINDS),
        "messages": _messages(db),
        "changes": [{**dict(r), "before": _load(r["before"]), "after": _load(r["after"])} for r in db.all(
            "SELECT at, what, before, after, why, source FROM changes ORDER BY at DESC, id DESC LIMIT ?",
            (CHANGES_SHOWN,))],
    }


def _messages(db: Database) -> dict[str, Any]:
    """The scheduled messages, as the coach's scheduler reads them (profile keys
    daily_message / weekly_message "off", daily_time / weekly_checkin)."""
    def profile(key: str) -> str | None:
        return db.value("SELECT value FROM profile WHERE key = ?", (key,))

    return {
        "daily": {"enabled": (profile("daily_message") or "on").lower() != "off",
                  "time": profile("daily_time") or os.environ.get("COACH_DAILY_TIME")
                  or Settings.daily_time.strftime("%H:%M")},
        "weekly": {"enabled": (profile("weekly_message") or "on").lower() != "off",
                   "when": profile("weekly_checkin") or os.environ.get("COACH_WEEKLY") or Settings.weekly},
    }


def _load(text: str | None) -> Any:
    return None if text is None else json.loads(text)


# --- commands ------------------------------------------------------------------------


async def set_targets(db: Database, body: dict[str, Any], now: datetime.datetime, api: Any = None) -> dict[str, Any]:
    changes = body.get("changes")
    if not isinstance(changes, dict) or not changes:
        raise WebError(400, "Send the targets to change as {changes: {...}}.")
    for field, value in changes.items():
        if field not in targets.TARGET_FIELDS:
            raise WebError(400, f"There is no target {field!r}.")
        if not _number(value) or value < 0:
            raise WebError(400, f"{field} must be a number of 0 or more.")
    if "step_goal" in changes:
        if changes["step_goal"] != int(changes["step_goal"]):
            raise WebError(400, "step_goal must be a whole number.")
        changes["step_goal"] = int(changes["step_goal"])
    before = targets.targets_on(db, now.date())
    try:
        after = targets.set_targets(db, now, changes, why=WHY, source="web")
    except ValueError as exc:
        raise WebError(400, f"Can't set those targets: {exc}.") from None

    goal = None
    moved = before is None or any(before[f] != after[f] for f in GOAL_FIELDS)
    if api is not None and moved:
        result = await mfp_goal.set_base_goal(db, api, now, why=WHY, source="web")
        if result is not None:
            goal = {"status": result["status"], "message": mfp_goal.describe(result)}
    return {**setup(db, {}, now), "mfp_goal": goal}


def set_phase(db: Database, body: dict[str, Any], now: datetime.datetime) -> dict[str, Any]:
    kind, rate, note = body.get("kind"), body.get("goal_rate_kg_week"), body.get("note")
    if kind not in targets.PHASE_KINDS:
        raise WebError(400, f"The phase kind must be one of {', '.join(targets.PHASE_KINDS)}.")
    if rate is not None and not _number(rate):
        raise WebError(400, "goal_rate_kg_week must be a number (negative = loss).")
    if note is not None and not isinstance(note, str):
        raise WebError(400, "The note must be text.")
    try:
        targets.set_phase(db, now, kind, _date(body.get("start_date"), "start_date"), rate, (note or "").strip() or None,
                          why=WHY, source="web")
    except ValueError as exc:
        raise WebError(400, f"Can't start that phase: {exc}.") from None
    return setup(db, {}, now)


def end_phase(db: Database, body: dict[str, Any], now: datetime.datetime) -> dict[str, Any]:
    end = body.get("end_date")
    try:
        ended = targets.end_phase(db, now, _date(end, "end_date") if end else None, why=WHY, source="web")
    except ValueError as exc:
        raise WebError(400, f"Can't end the phase: {exc}.") from None
    if ended is None:
        raise WebError(400, "No phase is running.")
    return setup(db, {}, now)


def set_training_plan(db: Database, body: dict[str, Any], now: datetime.datetime) -> dict[str, Any]:
    text = _text(body, "text", empty_ok=True)
    with db.transaction():
        old = db.value("SELECT text FROM training_plan ORDER BY id DESC LIMIT 1")
        if text != (old or ""):
            db.execute("INSERT INTO training_plan (text, created_at) VALUES (?, ?)", (text, _at(now)))
            _log(db, now, "training_plan", old, text)
    return setup(db, {}, now)


def add_note(db: Database, body: dict[str, Any], now: datetime.datetime) -> dict[str, Any]:
    text = _text(body, "text")
    with db.transaction():
        nid = db.execute("INSERT INTO notes (text, created_at, updated_at) VALUES (?, ?, ?)",
                         (text, _at(now), _at(now))).lastrowid
        _log(db, now, "note", None, {"id": nid, "text": text})
    return setup(db, {}, now)


def edit_note(db: Database, body: dict[str, Any], now: datetime.datetime) -> dict[str, Any]:
    text = _text(body, "text")
    with db.transaction():
        nid, old = _note(db, body)
        if text != old:
            db.execute("UPDATE notes SET text = ?, updated_at = ? WHERE id = ?", (text, _at(now), nid))
            _log(db, now, "note", {"id": nid, "text": old}, {"id": nid, "text": text})
    return setup(db, {}, now)


def delete_note(db: Database, body: dict[str, Any], now: datetime.datetime) -> dict[str, Any]:
    with db.transaction():
        nid, old = _note(db, body)
        db.execute("DELETE FROM notes WHERE id = ?", (nid,))
        _log(db, now, "note", {"id": nid, "text": old}, None)
    return setup(db, {}, now)


def set_profile(db: Database, body: dict[str, Any], now: datetime.datetime) -> dict[str, Any]:
    key = _text(body, "key")
    value = body.get("value")
    if value is not None and not isinstance(value, (str, int, float)):
        raise WebError(400, "The value must be text or a number.")
    value = None if value is None else str(value).strip() or None
    with db.transaction():
        old = db.value("SELECT value FROM profile WHERE key = ?", (key,))
        if value == old:
            return setup(db, {}, now)
        if value is None:
            db.execute("DELETE FROM profile WHERE key = ?", (key,))
        else:
            db.execute("INSERT INTO profile (key, value, updated_at) VALUES (?, ?, ?) ON CONFLICT (key) "
                       "DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at", (key, value, _at(now)))
        _log(db, now, f"profile.{key}", old, value)
    return setup(db, {}, now)


def set_messages(db: Database, body: dict[str, Any], now: datetime.datetime) -> dict[str, Any]:
    """Switch the daily and/or weekly message on or off."""
    given = {k: body[k] for k in ("daily", "weekly") if k in body}
    if not given or any(not isinstance(v, bool) for v in given.values()):
        raise WebError(400, "Send daily and/or weekly as true or false.")
    for name, on in given.items():
        set_profile(db, {"key": f"{name}_message", "value": None if on else "off"}, now)
    return setup(db, {}, now)


def add_measurement(db: Database, body: dict[str, Any], now: datetime.datetime) -> dict[str, Any]:
    day = _date(body.get("date"), "date").isoformat()
    kind, value = body.get("kind"), body.get("value")
    if kind not in MEASUREMENT_KINDS:
        raise WebError(400, f"The kind must be one of {', '.join(MEASUREMENT_KINDS)}.")
    if not _number(value) or value <= 0:
        raise WebError(400, "The value must be a number above 0.")
    with db.transaction():
        mid = db.execute("INSERT INTO measurements (date, kind, value, source, created_at) "
                         "VALUES (?, ?, ?, 'user', ?)", (day, kind, float(value), _at(now))).lastrowid
        _log(db, now, "measurement", None, {"id": mid, "date": day, "kind": kind, "value": float(value)})
    return setup(db, {}, now)


COMMANDS = {
    "setup/targets": set_targets,
    "setup/phase": set_phase,
    "setup/phase/end": end_phase,
    "setup/training-plan": set_training_plan,
    "setup/notes/add": add_note,
    "setup/notes/edit": edit_note,
    "setup/notes/delete": delete_note,
    "setup/profile": set_profile,
    "setup/measurements/add": add_measurement,
    "setup/messages": set_messages,
}


# --- helpers -------------------------------------------------------------------------


def _at(now: datetime.datetime) -> str:
    return now.isoformat(timespec="seconds")


def _log(db: Database, now: datetime.datetime, what: str, before: Any, after: Any) -> None:
    db.execute("INSERT INTO changes (at, what, before, after, why, source) VALUES (?, ?, ?, ?, ?, 'web')",
               (_at(now), what, None if before is None else json.dumps(before),
                None if after is None else json.dumps(after), WHY))


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _date(value: Any, name: str) -> datetime.date:
    try:
        return datetime.date.fromisoformat(value)
    except (TypeError, ValueError):
        raise WebError(400, f"{name} must be a date (YYYY-MM-DD).") from None


def _text(body: dict[str, Any], name: str, empty_ok: bool = False) -> str:
    value = body.get(name)
    if not isinstance(value, str) or (not empty_ok and not value.strip()):
        raise WebError(400, f"Send the {name} as text.")
    return value.strip()


def _note(db: Database, body: dict[str, Any]) -> tuple[int, str]:
    nid = body.get("id")
    row = db.one("SELECT text FROM notes WHERE id = ?", (nid,)) if _number(nid) else None
    if row is None:
        raise WebError(404, f"There is no note {nid!r}.")
    return int(nid), row["text"]
