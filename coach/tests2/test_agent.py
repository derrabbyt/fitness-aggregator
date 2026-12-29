import json

import anthropic
import httpx
import pytest

from fa_coach2.agent import MAX_ROUNDS, RESULT_CHARS, Agent, Tool
from tests2.fakes import message, text, tool_use


def echo_tool(calls: list | None = None, output: str = "42 rows") -> Tool:
    async def fn(args, now):
        if calls is not None:
            calls.append(args)
        return output
    return Tool("query", "Read-only SQL.", {"type": "object", "properties": {"sql": {"type": "string"}}}, fn)


def stored(db):
    return [(r["role"], r["kind"], json.loads(r["content"])) for r in db.all("SELECT * FROM messages ORDER BY id")]


async def test_tool_call_is_stored_and_replayed_next_turn(db, settings, model, clock):
    calls = []
    agent = Agent(model, db, settings, [echo_tool(calls)])
    model.script(tool_use("query", sql="SELECT 1"), text("You logged 42 rows.", input_tokens=900,
                                                            cache_read_input_tokens=700))
    assert await agent.run("how many rows?", clock.now()) == "You logged 42 rows."
    assert calls == [{"sql": "SELECT 1"}]
    roles = [(role, [b["type"] for b in content]) for role, _, content in stored(db)]
    assert roles == [("user", ["text", "text"]), ("assistant", ["tool_use"]), ("user", ["tool_result"]),
                     ("assistant", ["text"])]
    last = db.one("SELECT * FROM messages ORDER BY id DESC LIMIT 1")
    assert (last["input_tokens"], last["output_tokens"], last["cache_read_tokens"]) == (900, 100, 700)

    model.script(text("Yes, from the query."))
    await agent.run("did you look it up?", clock.advance(minutes=5))
    sent = model.requests[-1]["messages"]
    assert [m["role"] for m in sent] == ["user", "assistant", "user", "assistant", "user"]
    assert sent[1]["content"][0]["input"] == {"sql": "SELECT 1"}
    assert sent[2]["content"][0]["content"] == "42 rows"
    assert sent[-1]["content"][-1]["text"] == "did you look it up?"


async def test_scheduled_message_is_in_the_next_chat(db, settings, model, clock):
    agent = Agent(model, db, settings, [])
    model.script(text("Day done: 2350 kcal of 2400."), text("Yes, 2350."))
    await agent.run("Write the daily message.", clock.now(), kind="scheduled")
    await agent.run("what did you say earlier?", clock.advance(hours=1))
    sent = model.requests[-1]["messages"]
    assert sent[1]["role"] == "assistant" and sent[1]["content"][0]["text"] == "Day done: 2350 kcal of 2400."
    assert "scheduled" in sent[0]["content"][0]["text"]
    assert [k for _, k, _ in stored(db)] == ["scheduled", "scheduled", "chat", "chat"]


async def test_cache_breakpoints_on_system_and_history(db, settings, model, clock):
    agent = Agent(model, db, settings, [echo_tool()])
    model.script(text("hi"), tool_use("query", sql="x"), text("done"))
    await agent.run("hello", clock.now())
    await agent.run("look it up", clock.advance(minutes=1))
    first, second = model.requests[1], model.requests[2]
    assert first["system"][-1]["cache_control"] == {"type": "ephemeral"}
    marked = [i for i, m in enumerate(first["messages"]) if "cache_control" in m["content"][-1]]
    assert marked == [1, 2]  # the last history message and the new turn
    marked = [i for i, m in enumerate(second["messages"]) if "cache_control" in m["content"][-1]]
    assert marked == [1, 4]  # the history breakpoint stays; the moving one is on the tool result
    assert "cache_control" not in json.dumps(stored(db))  # never stored


async def test_rounds_are_capped(db, settings, model, clock):
    agent = Agent(model, db, settings, [echo_tool()])
    model.script(*[tool_use("query", sql=str(i)) for i in range(MAX_ROUNDS)], text("Stopping here."))
    assert await agent.run("dig deep", clock.now()) == "Stopping here."
    assert len(model.requests) == MAX_ROUNDS + 1
    assert "tool_choice" not in model.requests[MAX_ROUNDS - 1]
    assert model.requests[MAX_ROUNDS]["tool_choice"] == {"type": "none"}


async def test_tool_results_are_truncated(db, settings, model, clock):
    agent = Agent(model, db, settings, [echo_tool(output="x" * (RESULT_CHARS + 500))])
    model.script(tool_use("query", sql="SELECT *"), text("ok"))
    await agent.run("everything", clock.now())
    result = model.tool_results(1)[0]["content"]
    assert len(result) < RESULT_CHARS + 200
    assert result.endswith(f"[truncated: {RESULT_CHARS} of {RESULT_CHARS + 500} characters shown; ask for less, e.g. fewer rows]")


async def test_tool_errors_and_unknown_tools_go_back_to_the_model(db, settings, model, clock):
    async def broken(args, now):
        raise ValueError("no such table: foo")
    agent = Agent(model, db, settings, [Tool("query", "", {"type": "object"}, broken)])
    model.script(tool_use("query", sql="SELECT * FROM foo"), tool_use("nope"), text("sorry"))
    await agent.run("x", clock.now())
    result = model.tool_results(1)[0]
    assert (result["content"], result["is_error"]) == ("error: no such table: foo", True)
    assert model.tool_results(2)[0]["content"] == "unknown tool nope"


async def test_model_error_calls_the_hook_and_reraises(db, settings, model, clock):
    errors, oks = [], []
    agent = Agent(model, db, settings, [], on_model_error=errors.append, on_model_ok=lambda: oks.append(1))
    failure = anthropic.APIConnectionError(request=httpx.Request("POST", "https://api.anthropic.com/v1/messages"))
    model.script(failure)
    with pytest.raises(anthropic.APIConnectionError):
        await agent.run("hi", clock.now())
    assert errors == [failure] and oks == []

    model.script(text("back"))
    assert await agent.run("hi again", clock.advance(minutes=1)) == "back"
    assert oks == [1]
    # The failed turn's message stays in the history, merged with the next one.
    sent = model.requests[-1]["messages"]
    assert len(sent) == 1 and [b.get("text") for b in sent[0]["content"]][1::2] == ["hi", "hi again"]


async def test_thinking_is_sent_back_within_the_turn_but_not_replayed(db, settings, model, clock):
    agent = Agent(model, db, settings, [echo_tool()])
    thinking = {"type": "thinking", "thinking": "", "signature": "sig"}
    call = {"type": "tool_use", "id": "toolu_t1", "name": "query", "input": {"sql": "x"}}
    model.script(message([thinking, call], "tool_use"), text("done"))
    await agent.run("x", clock.now())
    assert model.requests[1]["messages"][1]["content"][0] == thinking
    model.script(text("ok"))
    await agent.run("y", clock.advance(minutes=1))
    assert "thinking" not in json.dumps(model.requests[-1]["messages"])
    assert "sig" in db.value("SELECT content FROM messages WHERE role = 'assistant' ORDER BY id LIMIT 1")
