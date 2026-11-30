"""Unprompted messages: urgent ones right away, the rest in one evening
bundle, and items deferred to the weekly report (tables from
migrations/11_messaging.sql). Shared by every feature that messages the user
on its own (jobs), as opposed to replies in the chat. There is no daily cap.

- `send(coach, text, now, kind=..., buttons=..., ref=...)`: urgent, sent
  right away through `coach.say` and logged: day questions, reset questions,
  proposals, phase cards, the weekly check-in, reviews.
- `bundle(coach, day, text, now, kind=...)`: non-urgent (evening recap and
  missing-log reminder, training feedback, new exercise, measurement
  reminders). Held for the day's bundle, which `send_bundle` sends as one
  message (kind `BUNDLE`, no buttons) once a day, at the first scheduler
  tick from the evening reminder time (`messaging.evening_reminder_time`)
  when something is held (features/day_bundle.py runs it after the other
  jobs). An item held after that day's bundle went out waits for the next
  evening. Without an evening reminder time (no active phase, or none set)
  there is nothing to wait for: the item goes out right away.
- `held(coach)`: the items waiting for the next bundle, oldest first.
- `quiet(now)`: quiet hours, 22:00 to 08:00. An urgent message the coach
  finds on its own then (day questions from the 4-hourly sync) waits until
  08:00; anything answering a user action (replies, cards) is never held.
- `sent_today(coach, now)`: unprompted messages sent today (local date of `now`).
- `last_sent_at(coach, kind)`: when the latest message of `kind` went out, or None.

Held items are rows of `deferred_items` with source `bundle:<kind>`; once
sent they become `bundled:<kind>` (kept, so what went out stays on record).
Neither is a weekly-report item.

Deferred items (non-urgent observations held back for the weekly report):
- `defer(coach, day, text, source, now)` stores one.
- `deferred(coach, start, end)`: items whose day falls in [start, end]
  (dates inclusive), oldest first; the weekly report reads its week's here.
"""

import datetime
from typing import TYPE_CHECKING, Any

from . import phases
from .ports import Buttons

if TYPE_CHECKING:
    from .core import Coach

Date = datetime.date

BUNDLE = "day-bundle"  # the bundle's kind in unprompted_messages and its once key
HELD = "bundle:"  # deferred_items.source prefix of an item waiting for the bundle
BUNDLED = "bundled:"  # ... and of one that went out in a bundle
QUIET_FROM, QUIET_UNTIL = datetime.time(22, 0), datetime.time(8, 0)  # `quiet`


def quiet(now: datetime.datetime) -> bool:
    """Quiet hours (QUIET_FROM to QUIET_UNTIL, local time): what the coach
    finds on its own then (a night sync's day questions) waits until
    QUIET_UNTIL. Anything answering the user (replies, cards) is never held."""
    return now.time() >= QUIET_FROM or now.time() < QUIET_UNTIL


def sent_today(coach: "Coach", now: datetime.datetime) -> int:
    return coach.db.value("SELECT COUNT(*) FROM unprompted_messages WHERE day = ?", (now.date().isoformat(),))


def last_sent_at(coach: "Coach", kind: str) -> datetime.datetime | None:
    at = coach.db.value("SELECT MAX(at) FROM unprompted_messages WHERE kind = ?", (kind,))
    return datetime.datetime.fromisoformat(at) if at else None


def send(
    coach: "Coach",
    text: str,
    now: datetime.datetime,
    *,
    kind: str,
    buttons: Buttons = (),
    ref: str | None = None,
) -> None:
    """Send one unprompted message now. `kind` names the sender, e.g. "day-question"."""
    coach.db.execute(
        "INSERT INTO unprompted_messages (day, kind, exempt, at) VALUES (?, ?, 0, ?)",
        (now.date().isoformat(), kind, now.isoformat(timespec="seconds")),
    )
    coach.say(text, buttons, ref)


def bundle(coach: "Coach", day: Date, text: str, now: datetime.datetime, *, kind: str) -> None:
    """Hold `text` (about `day`) for the evening bundle; send it now when there
    is no evening reminder time to wait for."""
    if _evening_time(coach) is None:
        send(coach, text, now, kind=kind)
        return
    coach.db.execute(
        "INSERT INTO deferred_items (day, source, text, created_at) VALUES (?, ?, ?, ?)",
        (day.isoformat(), HELD + kind, text, now.isoformat(timespec="seconds")),
    )


def held(coach: "Coach") -> list[dict[str, Any]]:
    """Items waiting for the next bundle: {day, kind, text}, oldest first."""
    rows = coach.db.all("SELECT day, source, text FROM deferred_items WHERE source LIKE ? ORDER BY id", (HELD + "%",))
    return [{"day": r["day"], "kind": r["source"][len(HELD):], "text": r["text"]} for r in rows]


def send_bundle(coach: "Coach", now: datetime.datetime) -> bool:
    """Send the held items as one message if it's due: something is held and
    it's past today's evening reminder time with no bundle sent today yet (or
    there is no evening time any more). Returns whether it went out."""
    evening = _evening_time(coach)
    if evening is not None and now.time() < evening:
        return False
    with coach.db.transaction():
        rows = coach.db.all("SELECT id, text FROM deferred_items WHERE source LIKE ? ORDER BY id", (HELD + "%",))
        if not rows:
            return False
        if evening is not None and not coach.db.once(f"{BUNDLE}:{now.date().isoformat()}", now):
            return False
        coach.db.execute("UPDATE deferred_items SET source = ? || substr(source, ?) WHERE source LIKE ? AND id <= ?",
                         (BUNDLED, len(HELD) + 1, HELD + "%", rows[-1]["id"]))
    send(coach, "\n\n".join(r["text"] for r in rows), now, kind=BUNDLE)
    return True


def _evening_time(coach: "Coach") -> datetime.time | None:
    at = phases.params(coach)["messaging"].get("evening_reminder_time")
    return datetime.time.fromisoformat(at) if at else None


def defer(coach: "Coach", day: Date, text: str, source: str, now: datetime.datetime) -> None:
    """Hold `text` (about `day`) back for the weekly report."""
    coach.db.execute(
        "INSERT INTO deferred_items (day, source, text, created_at) VALUES (?, ?, ?, ?)",
        (day.isoformat(), source, text, now.isoformat(timespec="seconds")),
    )


def deferred(coach: "Coach", start: Date, end: Date) -> list[dict[str, Any]]:
    """Deferred items about days from `start` to `end` (inclusive): {day, source, text}."""
    rows = coach.db.all(
        "SELECT day, source, text FROM deferred_items WHERE day BETWEEN ? AND ?"
        " AND source NOT LIKE ? AND source NOT LIKE ? ORDER BY day, id",
        (start.isoformat(), end.isoformat(), HELD + "%", BUNDLED + "%"),
    )
    return [dict(row) for row in rows]
