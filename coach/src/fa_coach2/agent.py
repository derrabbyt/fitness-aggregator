"""The agent: one model, the tool loop, and every message stored.

A run sends the system prompt, the replayed history and the new user turn,
runs the tools the model calls and feeds their results back, at most
MAX_ROUNDS times, then returns the model's final text. Every message (user,
assistant with its tool calls, tool results) is stored in `messages`, with
the token usage on assistant rows."""

import copy
import datetime
import inspect
import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

import anthropic

from . import memory
from .config import Settings
from .db import Database
from .prompt import build_system

logger = logging.getLogger("fa-coach2")

MAX_ROUNDS = 15
MAX_TOKENS = 16000
RESULT_CHARS = 32_000  # ~8k tokens per tool result
CACHED = {"type": "ephemeral"}


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    input_schema: dict[str, Any]
    fn: Callable[[dict[str, Any], datetime.datetime], Awaitable[str]]

    def spec(self) -> dict[str, Any]:
        return {"name": self.name, "description": self.description, "input_schema": self.input_schema}


class Agent:
    def __init__(self, client: Any, db: Database, settings: Settings, tools: list[Tool],
                 on_model_error: Callable[[Exception], Any] | None = None,
                 on_model_ok: Callable[[], Any] | None = None):
        self.client = client  # anthropic.AsyncAnthropic, or a fake in tests
        self.db = db
        self.settings = settings
        self.tools = {t.name: t for t in tools}
        self.on_model_error = on_model_error
        self.on_model_ok = on_model_ok

    async def run(self, user_content: str | list[dict[str, Any]], now: datetime.datetime, kind: str = "chat") -> str:
        """One turn: `user_content` is the user's text (or content blocks);
        kind "scheduled" marks the daily/weekly prompts. Returns the reply."""
        await self._model(memory.fold_if_needed(self.client, self.db, self.settings, now))
        system = build_system(self.db, now)
        system[-1] = {**system[-1], "cache_control": CACHED}
        self._store("user", _user_blocks(user_content, now, kind), now, kind)
        messages = memory.replay(self.db)
        history_end = len(messages) - 2  # the last message before this turn
        rounds = 0
        while True:
            params: dict[str, Any] = {"model": self.settings.model, "max_tokens": MAX_TOKENS, "system": system,
                                      "messages": _with_breakpoints(messages, history_end)}
            if self.tools:
                params["tools"] = [t.spec() for t in self.tools.values()]
                if rounds >= MAX_ROUNDS:
                    params["tool_choice"] = {"type": "none"}
            response = await self._model(self.client.messages.create(**params))
            content = [b.model_dump(mode="json", exclude_none=True) for b in response.content]
            self._store("assistant", content, now, kind, response.usage)
            messages.append({"role": "assistant", "content": content})
            calls = [b for b in content if b["type"] == "tool_use"]
            if not calls:
                break
            if response.stop_reason == "tool_use":
                rounds += 1
                results = [await self._execute(c, now) for c in calls]
            else:  # cut off mid-call (e.g. max_tokens): answer the calls, keep the pairs intact
                results = [_result(c["id"], "not run: the reply was cut off", True) for c in calls]
            self._store("user", results, now, kind)
            messages.append({"role": "user", "content": results})
            if response.stop_reason != "tool_use":
                break
        await _call(self.on_model_ok)
        return "\n\n".join(b["text"] for b in content if b["type"] == "text").strip()

    async def _model(self, call: Awaitable[Any]) -> Any:
        """Await a model call; on an API error tell `on_model_error` and re-raise."""
        try:
            return await call
        except anthropic.AnthropicError as exc:
            logger.warning("model call failed: %s", type(exc).__name__)
            await _call(self.on_model_error, exc)
            raise

    async def _execute(self, call: dict[str, Any], now: datetime.datetime) -> dict[str, Any]:
        tool = self.tools.get(call["name"])
        if tool is None:
            return _result(call["id"], f"unknown tool {call['name']}", True)
        try:
            out = await tool.fn(call["input"], now)
        except Exception as exc:  # the model sees the error and can try something else
            logger.warning("tool %s failed: %r", call["name"], exc)
            return _result(call["id"], f"error: {exc}", True)
        return _result(call["id"], truncate(str(out)))

    def _store(self, role: str, content: list[dict[str, Any]], now: datetime.datetime, kind: str,
               usage: Any = None) -> None:
        tokens = (None,) * 4
        if usage is not None:
            tokens = (usage.input_tokens, usage.output_tokens, getattr(usage, "cache_read_input_tokens", None),
                      getattr(usage, "cache_creation_input_tokens", None))
            logger.info("model: in %s (cache read %s, write %s), out %s", tokens[0], tokens[2], tokens[3], tokens[1])
        self.db.execute(
            "INSERT INTO messages (at, role, content, kind, input_tokens, output_tokens, cache_read_tokens,"
            " cache_write_tokens) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (now.isoformat(timespec="seconds"), role, json.dumps(content, ensure_ascii=False), kind, *tokens))


def truncate(text: str, limit: int = RESULT_CHARS) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n[truncated: {limit} of {len(text)} characters shown; ask for less, e.g. fewer rows]"


def _result(tool_use_id: str, text: str, is_error: bool = False) -> dict[str, Any]:
    block = {"type": "tool_result", "tool_use_id": tool_use_id, "content": text}
    return {**block, "is_error": True} if is_error else block


def _user_blocks(content: str | list[dict[str, Any]], now: datetime.datetime, kind: str) -> list[dict[str, Any]]:
    """The user's content with a timestamp block in front, so the model knows when each message came."""
    blocks = [{"type": "text", "text": content}] if isinstance(content, str) else list(content)
    stamp = f"[{now:%a %Y-%m-%d %H:%M}{', scheduled' if kind == 'scheduled' else ''}]"
    return [{"type": "text", "text": stamp}, *blocks]


def _with_breakpoints(messages: list[dict[str, Any]], history_end: int) -> list[dict[str, Any]]:
    """A copy with cache breakpoints on the last history message and the last message."""
    out = copy.deepcopy(messages)
    for i in {history_end, len(out) - 1}:
        if i >= 0:
            blocks = [b for b in out[i]["content"] if b.get("type") not in memory.THINKING]
            if blocks:
                blocks[-1]["cache_control"] = CACHED
    return out


async def _call(fn: Callable[..., Any] | None, *args: Any) -> None:
    """Call a hook that may be sync or async."""
    if fn is not None:
        result = fn(*args)
        if inspect.isawaitable(result):
            await result
