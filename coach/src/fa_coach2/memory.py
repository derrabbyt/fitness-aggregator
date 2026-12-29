"""The conversation the agent remembers: every stored message after the
current summary, replayed as the API takes it, and the folding of the oldest
turns into the summary once the replay grows past `settings.history_tokens`.

A turn starts at a user message that isn't only tool results, so folding
whole turns never splits a tool_use from its tool_result. Thinking blocks are
stored but not replayed: they are only valid in the request sequence that
produced them, and the system prompt changes between turns."""

import datetime
import json
import logging
from typing import Any

from .config import Settings
from .db import Database

logger = logging.getLogger("fa-coach2")

IMAGE_TOKENS = 1600  # a photo as the API counts it, roughly
KEEP_SHARE = 0.5  # after folding, the replay is at most this share of the budget
SUMMARY_MAX_TOKENS = 4000
TOOL_RESULT_CHARS = 1500  # of each tool result in the summariser's transcript
SUMMARISE = """You keep the running summary of a chat between a personal nutrition and \
training coach and its one user. Rewrite the summary so it also covers the conversation \
below, then answer with the new summary only.

Keep: decisions, changes the user approved or declined (with numbers and dates), open \
questions and proposals, the user's preferences and anything they said that matters \
later. Drop small talk and numbers that can be looked up again in the data. The user's \
notes are kept separately: don't copy them. Plain text, short, dated where it matters."""

THINKING = ("thinking", "redacted_thinking")


def estimate_tokens(content: list[dict[str, Any]]) -> int:
    """About 4 characters per token; an image counts as IMAGE_TOKENS."""
    total = 0
    for block in content:
        if block.get("type") == "image":
            total += IMAGE_TOKENS
        elif block.get("type") not in THINKING:
            total += len(json.dumps(block, ensure_ascii=False)) // 4
    return total


def rows_after_summary(db: Database) -> list[dict[str, Any]]:
    """Stored messages not yet folded into the summary, oldest first, content parsed."""
    through = db.value("SELECT through_message_id FROM summary ORDER BY id DESC LIMIT 1") or 0
    rows = db.all("SELECT id, at, role, content FROM messages WHERE id > ? ORDER BY id", (through,))
    return [{"id": r["id"], "at": r["at"], "role": r["role"], "content": json.loads(r["content"])} for r in rows]


def replay(db: Database) -> list[dict[str, Any]]:
    """The stored history as API messages: thinking left out, unanswered tool
    calls given an error result, consecutive same-role messages merged, and
    starting with a user message."""
    messages: list[dict[str, Any]] = []
    rows = rows_after_summary(db)
    for i, row in enumerate(rows):
        content = [b for b in row["content"] if b.get("type") not in THINKING]
        if row["role"] == "assistant" and not content:
            content = [{"type": "text", "text": "(no reply)"}]
        _append(messages, row["role"], content)
        if row["role"] == "assistant":
            # A crash between a tool call and its stored result: answer the call here.
            answered = {b.get("tool_use_id") for b in rows[i + 1]["content"]} if i + 1 < len(rows) else set()
            missing = [{"type": "tool_result", "tool_use_id": b["id"], "content": "not run", "is_error": True}
                       for b in content if b.get("type") == "tool_use" and b["id"] not in answered]
            if missing:
                _append(messages, "user", missing)
    while messages and messages[0]["role"] != "user":
        messages.pop(0)
    return messages


def _append(messages: list[dict[str, Any]], role: str, content: list[dict[str, Any]]) -> None:
    if messages and messages[-1]["role"] == role:
        merged = messages[-1]["content"] + content
        # Tool results must come first in a user message.
        merged.sort(key=lambda b: b.get("type") != "tool_result")
        messages[-1] = {"role": role, "content": merged}
    else:
        messages.append({"role": role, "content": list(content)})


def _turn_start(row: dict[str, Any]) -> bool:
    return row["role"] == "user" and any(b.get("type") != "tool_result" for b in row["content"])


async def fold_if_needed(client: Any, db: Database, settings: Settings, now: datetime.datetime) -> bool:
    """Fold the oldest whole turns into the summary when the replay is over
    budget, keeping at least the newest turn. One model call; True if folded."""
    rows = rows_after_summary(db)
    sizes = [estimate_tokens(r["content"]) for r in rows]
    total = sum(sizes)
    if total <= settings.history_tokens:
        return False
    keep_under = settings.history_tokens * KEEP_SHARE
    starts = [i for i, r in enumerate(rows) if _turn_start(r)]
    cut = None
    for i in starts[1:]:  # never fold the newest turn
        cut = i
        if sum(sizes[i:]) <= keep_under:
            break
    if cut is None:
        return False
    folded = rows[:cut]
    previous = db.value("SELECT text FROM summary ORDER BY id DESC LIMIT 1")
    prompt = (f"Current summary:\n{previous or '(none yet)'}\n\n"
              f"Conversation to fold in:\n{transcript(folded)}")
    response = await client.messages.create(
        model=settings.model, max_tokens=SUMMARY_MAX_TOKENS, system=SUMMARISE,
        messages=[{"role": "user", "content": prompt}])
    text = "\n".join(b.text for b in response.content if b.type == "text").strip()
    logger.info("summary: folded %d messages (~%d tokens); in %s, out %s", len(folded), sum(sizes[:cut]),
                response.usage.input_tokens, response.usage.output_tokens)
    db.execute("INSERT INTO summary (text, through_message_id, created_at) VALUES (?, ?, ?)",
               (text, folded[-1]["id"], now.isoformat(timespec="seconds")))
    return True


def transcript(rows: list[dict[str, Any]]) -> str:
    """Messages as plain text for the summariser."""
    lines = []
    for row in rows:
        for b in row["content"]:
            kind = b.get("type")
            if kind == "text":
                who = "User" if row["role"] == "user" else "Coach"
                lines.append(f"[{row['at'][:16]}] {who}: {b['text']}")
            elif kind == "tool_use":
                lines.append(f"Coach called {b['name']}({json.dumps(b['input'], ensure_ascii=False)})")
            elif kind == "tool_result":
                lines.append(f"Result: {_result_text(b)[:TOOL_RESULT_CHARS]}")
            elif kind == "image":
                lines.append("User: [photo]")
    return "\n".join(lines)


def _result_text(block: dict[str, Any]) -> str:
    content = block.get("content")
    if isinstance(content, list):
        return " ".join(c.get("text", "") for c in content if isinstance(c, dict))
    return str(content or "")
