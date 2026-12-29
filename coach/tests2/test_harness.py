import datetime

from tests2.fakes import exercise, food, session, text, tool_use


async def test_fake_api_serves_days_and_sessions(api):
    api.days["2026-12-01"] = {"food": food(2300), "weight_kg": 67.5, "steps": 9000}
    api.sessions.append(session("s1", "2026-12-01", exercise("Pull Up", (None, 8))))
    days = await api.mfp_days(datetime.date(2026, 12, 1), datetime.date(2026, 12, 2))
    assert [d["food"]["kcal"] for d in days] == [2300, None]
    assert [s["id"] for s in await api.hevy_sessions(datetime.date(2026, 12, 1), datetime.date(2026, 12, 1))] == ["s1"]
    assert api.ranges("mfp_days") == [("2026-12-01", "2026-12-02")]


async def test_fake_model_scripts_a_tool_round(model):
    model.script(tool_use("query", sql="SELECT 1"), text("done"))
    first = await model.messages.create(model="m", messages=[{"role": "user", "content": "hi"}])
    assert first.stop_reason == "tool_use" and first.content[0].input == {"sql": "SELECT 1"}
    call = first.content[0]
    second = await model.messages.create(model="m", messages=[
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": [b.model_dump() for b in first.content]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": call.id, "content": "1"}]},
    ])
    assert second.content[0].text == "done" and second.usage.input_tokens == 1000
    assert model.tool_results(1) == [{"type": "tool_result", "tool_use_id": call.id, "content": "1"}]


def test_clock(clock):
    start = clock.now()
    assert clock.advance(days=1) - start == datetime.timedelta(days=1)
