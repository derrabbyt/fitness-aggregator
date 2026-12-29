import dataclasses
import json

from fa_coach2 import memory
from fa_coach2.agent import Agent, Tool
from tests2.fakes import text, tool_use


def add(db, role, content, at="2026-12-07T09:00:00+01:00"):
    db.execute("INSERT INTO messages (at, role, content) VALUES (?, ?, ?)", (at, role, json.dumps(content)))
    return db.value("SELECT max(id) FROM messages")


def user(t):
    return [{"type": "text", "text": t}]


async def test_over_budget_folds_old_turns_and_keeps_pairs(db, settings, model, clock):
    settings = dataclasses.replace(settings, history_tokens=2000)
    db.execute("INSERT INTO notes (text, created_at, updated_at) VALUES ('NOTE: no dairy', 't', 't')")
    big = "x" * 2000  # ~500 tokens
    for i in range(6):
        add(db, "user", user(f"question {i} {big}"))
        add(db, "assistant", [{"type": "tool_use", "id": f"t{i}", "name": "query", "input": {"sql": "x"}}])
        add(db, "user", [{"type": "tool_result", "tool_use_id": f"t{i}", "content": "1"}])
        add(db, "assistant", [{"type": "text", "text": f"answer {i}"}])

    async def query(args, now):
        return "1"
    agent = Agent(model, db, settings, [Tool("query", "", {"type": "object"}, query)])
    model.script(text("Summary: the user asked six questions."), text("ok"))
    await agent.run("next", clock.now())

    summarise, chat = model.requests
    prompt = summarise["messages"][0]["content"]
    assert "question 0" in prompt and "NOTE: no dairy" not in prompt and "NOTE" not in summarise["system"]
    row = db.one("SELECT * FROM summary")
    assert row["text"] == "Summary: the user asked six questions."
    sent = chat["messages"]
    assert sent[0]["role"] == "user" and sent[0]["content"][0]["type"] == "text"  # starts at a turn
    assert memory.estimate_tokens([b for m in sent for b in m["content"]]) <= 1000 + 50
    uses = {b["id"] for m in sent for b in m["content"] if b["type"] == "tool_use"}
    results = {b["tool_use_id"] for m in sent for b in m["content"] if b["type"] == "tool_result"}
    assert uses == results and uses  # every replayed call has its result
    assert "Summary: the user asked six questions." in chat["system"][-1]["text"]
    assert "NOTE: no dairy" in chat["system"][-1]["text"]  # notes stay in the prompt


async def test_under_budget_nothing_is_folded(db, settings, model, clock):
    add(db, "user", user("hi"))
    add(db, "assistant", user("hello"))
    assert not await memory.fold_if_needed(model, db, settings, clock.now())
    assert model.requests == []


async def test_newest_turn_is_never_folded(db, settings, model, clock):
    settings = dataclasses.replace(settings, history_tokens=10)
    add(db, "user", user("x" * 1000))
    assert not await memory.fold_if_needed(model, db, settings, clock.now())


async def test_summary_moves_the_replay_start(db, settings, model, clock):
    settings = dataclasses.replace(settings, history_tokens=300)
    add(db, "user", user("old " + "x" * 2000))
    add(db, "assistant", user("old answer"))
    newest = add(db, "user", user("new"))
    model.script(text("S1"))
    assert await memory.fold_if_needed(model, db, settings, clock.now())
    assert db.value("SELECT through_message_id FROM summary") == newest - 1
    assert memory.replay(db) == [{"role": "user", "content": user("new")}]


def test_replay_answers_an_unanswered_tool_call(db):
    add(db, "user", user("hi"))
    add(db, "assistant", [{"type": "tool_use", "id": "t1", "name": "query", "input": {}}])
    add(db, "user", user("hello?"))
    sent = memory.replay(db)
    assert [m["role"] for m in sent] == ["user", "assistant", "user"]
    assert sent[2]["content"][0] == {"type": "tool_result", "tool_use_id": "t1", "content": "not run", "is_error": True}
    assert sent[2]["content"][1] == user("hello?")[0]


def test_estimate_tokens():
    assert memory.estimate_tokens(user("x" * 400)) == len(json.dumps(user("x" * 400)[0])) // 4
    assert memory.estimate_tokens([{"type": "image", "source": {"data": "y" * 10**6}}]) == memory.IMAGE_TOKENS
