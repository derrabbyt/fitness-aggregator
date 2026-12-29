"""Fakes for v2 tests: a fixed clock, the api's sync endpoints and MCP tools,
and a model client with scripted replies (Anthropic SDK shapes)."""

import copy
import datetime
import itertools
from typing import Any

from anthropic.types import Message

TZ = datetime.timezone(datetime.timedelta(hours=1))  # Europe/Vienna in winter


class FakeClock:
    def __init__(self, start: datetime.datetime = datetime.datetime(2026, 12, 7, 9, 0, tzinfo=TZ)):
        self.current = start

    def now(self) -> datetime.datetime:
        return self.current

    def advance(self, **delta: float) -> datetime.datetime:
        self.current += datetime.timedelta(**delta)
        return self.current


class FakeApi:
    """fa-api with canned data; every call is recorded as (name, args).

    `days` maps "YYYY-MM-DD" to the parts of that MFP day that differ from an
    empty day (see `mfp_day`); `sessions` holds Hevy sessions (see `session`);
    `tool_results` maps an MCP tool name to what a call returns. A name in
    `fail` raises like an unreachable api."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.days: dict[str, dict[str, Any]] = {}
        self.sessions: list[dict[str, Any]] = []
        self.tools: dict[str, list[dict[str, Any]]] = {}  # server -> MCP tool list
        self.tool_results: dict[str, Any] = {}
        self.fail: set[str] = set()

    async def mfp_days(self, start: datetime.date, end: datetime.date, fast: bool = False) -> list[dict[str, Any]]:
        self._call("mfp_days", start=start, end=end, fast=fast)
        out, day = [], start
        while day <= end:
            record = mfp_day(day.isoformat(), **self.days.get(day.isoformat(), {}))
            if fast:  # like the api: no `complete`, entries counted per meal
                record["food"] = {**record["food"], "complete": None,
                                  "entries": min(record["food"]["entries"], 1)}
            out.append(record)
            day += datetime.timedelta(days=1)
        return out

    async def hevy_sessions(self, start: datetime.date, end: datetime.date) -> list[dict[str, Any]]:
        self._call("hevy_sessions", start=start, end=end)
        found = [s for s in self.sessions if start.isoformat() <= s["date"] <= end.isoformat()]
        return sorted(found, key=lambda s: s["start"], reverse=True)  # newest first, like Hevy

    async def list_tools(self, server: str) -> list[dict[str, Any]]:
        self._call("list_tools", server=server)
        return list(self.tools.get(server, []))

    async def call_tool(self, server: str, name: str, args: dict[str, Any]) -> Any:
        self._call(name, server=server, args=dict(args))
        return self.tool_results.get(name, {})

    def _call(self, name: str, **args: Any) -> None:
        self.calls.append((name, args))
        if name in self.fail:
            raise RuntimeError("502 Bad Gateway")

    def ranges(self, name: str) -> list[tuple[str, str]]:
        return [(a["start"].isoformat(), a["end"].isoformat()) for n, a in self.calls if n == name]


def mfp_day(date: str, *, food: dict[str, Any] | None = None, weight_kg: float | None = None,
            steps: int | None = None, run_steps_removed: int = 0,
            exercises: list[dict[str, Any]] | None = None, error: str | None = None) -> dict[str, Any]:
    """One day as `GET /api/sync/mfp` returns it."""
    empty = {"kcal": None, "protein_g": None, "carbs_g": None, "fat_g": None, "fiber_g": None,
             "produce_g": None, "complete": False, "entries": 0}
    return {"date": date, "food": {**empty, **(food or {})}, "weight_kg": weight_kg, "steps": steps,
            "run_steps_removed": run_steps_removed, "exercises": exercises or [], "error": error}


def food(kcal: float, protein_g: float = 150, carbs_g: float = 250, fat_g: float = 60,
         fiber_g: float | None = 30, complete: bool = False, entries: int = 8) -> dict[str, Any]:
    return {"kcal": kcal, "protein_g": protein_g, "carbs_g": carbs_g, "fat_g": fat_g, "fiber_g": fiber_g,
            "produce_g": None, "complete": complete, "entries": entries}


def run(kcal: float, distance_km: float, minutes: float, start: str | None = None) -> dict[str, Any]:
    return {"name": "Running (jogging)", "source": "strava", "run": True, "kcal": kcal,
            "distance_km": distance_km, "minutes": minutes, "start": start}


def session(id: str, date: str, *exercises: dict[str, Any], hour: int = 6, name: str = "Pull") -> dict[str, Any]:
    """One Hevy session as `GET /api/sync/hevy` returns it."""
    return {"id": id, "name": name, "date": date, "start": f"{date}T{hour:02d}:30:00+01:00",
            "end": f"{date}T{hour + 1:02d}:30:00+01:00", "minutes": 60, "exercises": list(exercises)}


def exercise(title: str, *sets: tuple[float | None, int], exercise_id: str | None = None,
             exercise_type: str | None = "weight_reps") -> dict[str, Any]:
    """`sets` as (weight_kg, reps)."""
    return {"exercise_id": exercise_id or title.lower().replace(" ", "-"), "title": title,
            "exercise_type": exercise_type,
            "sets": [{"type": "normal", "weight_kg": w, "reps": r, "distance_m": None, "duration_s": None,
                      "rpe": None} for w, r in sets]}


# --- the model ------------------------------------------------------------------

_ids = itertools.count(1)


def text(reply: str, **usage: int) -> Message:
    """A model turn that only answers."""
    return message([{"type": "text", "text": reply}], "end_turn", **usage)


def tool_use(name: str, say: str | None = None, **input: Any) -> Message:
    """A model turn that calls one tool (optionally saying something first)."""
    return tool_uses((name, input), say=say)


def tool_uses(*calls: tuple[str, dict[str, Any]], say: str | None = None) -> Message:
    """A model turn that calls several tools at once."""
    blocks = [{"type": "text", "text": say}] if say else []
    blocks += [{"type": "tool_use", "id": f"toolu_{next(_ids):04d}", "name": n, "input": i} for n, i in calls]
    return message(blocks, "tool_use")


def message(content: list[dict[str, Any]], stop_reason: str, input_tokens: int = 1000,
            output_tokens: int = 100, cache_read_input_tokens: int = 0) -> Message:
    return Message.model_validate({
        "id": f"msg_{next(_ids):04d}", "type": "message", "role": "assistant", "model": "fake",
        "content": content, "stop_reason": stop_reason, "stop_sequence": None,
        "usage": {"input_tokens": input_tokens, "output_tokens": output_tokens,
                  "cache_read_input_tokens": cache_read_input_tokens, "cache_creation_input_tokens": 0},
    })


class FakeModel:
    """Stands in for `anthropic.AsyncAnthropic`: `await model.messages.create(**kw)`
    returns the scripted replies in order (an Exception is raised instead) and
    records each request's keyword arguments in `requests`."""

    def __init__(self, *replies: Message | Exception) -> None:
        self.replies: list[Message | Exception] = list(replies)
        self.requests: list[dict[str, Any]] = []
        self.messages = self  # so `client.messages.create` works

    def script(self, *replies: Message | Exception) -> None:
        self.replies.extend(replies)

    async def create(self, **kwargs: Any) -> Message:
        self.requests.append(copy.deepcopy(kwargs))
        if not self.replies:
            raise AssertionError("unexpected model call")
        item = self.replies.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def tool_results(self, n: int) -> list[dict[str, Any]]:
        """The tool_result blocks code sent back in request n (0-based)."""
        last = self.requests[n]["messages"][-1]
        return [b for b in last["content"] if isinstance(b, dict) and b.get("type") == "tool_result"]


# --- Telegram side (ticket 07) ----------------------------------------------------


class FakeOutbox:
    """Stands in for the Telegram outbox: `await outbox(text, buttons=None)` records (text, buttons)."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, Any]] = []

    async def __call__(self, text: str, buttons: Any = None) -> None:
        self.sent.append((text, buttons))

    def texts(self) -> list[str]:
        return [t for t, _ in self.sent]


class FakeTranscriber:
    """Returns `text` for every voice note (or raises `fail`); records the paths."""

    def __init__(self, text: str = "", fail: Exception | None = None) -> None:
        self.text = text
        self.fail = fail
        self.paths: list[Any] = []

    async def transcribe(self, path: Any) -> str:
        self.paths.append(path)
        if self.fail is not None:
            raise self.fail
        return self.text
