"""The full chat log (migration 26): every message the user sends and every
message the coach sends (replies, its own messages from jobs, answers to
taps), kept for audits and never trimmed. The core records both
(`Coach.on_message`, `Coach.say`); edits aren't logged. A reply is stamped
with the time of the user's message, anything else with its send time. The
model's window is the separate, short `chat_history` (features/chat.py)."""

import datetime
from typing import Any


def record(coach, at: datetime.datetime, role: str, text: str) -> None:
    coach.db.execute("INSERT INTO chat_log (at, role, text) VALUES (?, ?, ?)",
                     (at.isoformat(timespec="seconds"), role, text))


def entries(coach) -> list[dict[str, Any]]:
    """Every logged message, oldest first: {"at", "role", "text"}."""
    return [dict(r) for r in coach.db.all("SELECT at, role, text FROM chat_log ORDER BY id")]
