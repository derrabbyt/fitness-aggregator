import json
import sqlite3

import pytest

from fa_coach2 import targets
from fa_coach2.agent import Agent
from fa_coach2.tools import build_tools, is_write
from tests2.fakes import text, tool_use

READ = {"readOnlyHint": True, "openWorldHint": True}
ADDS = {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": True}
OBJ = {"type": "object", "properties": {}}


def mcp(name, annotations=None, description="does a thing"):
    return {"name": name, "description": description, "inputSchema": OBJ, "annotations": annotations}


@pytest.fixture
def steps_db(tmp_path):
    path = tmp_path / "health" / "steps.db"
    path.parent.mkdir()
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE steps (start TEXT, end TEXT, count INTEGER)")
    con.execute("INSERT INTO steps VALUES ('2026-12-06T10:00', '2026-12-06T10:01', 120)")
    con.commit()
    con.close()
    return path


@pytest.fixture
async def tools(db, api, settings, steps_db):
    api.tools = {
        "mfp": [mcp("fitness_get_day", READ), mcp("fitness_log_food", ADDS), mcp("fitness_set_goal", ADDS),
                mcp("fitness_get_goal", READ)],
        "hevy": [mcp("hevy_list_workouts")],  # no annotations: read by name
    }
    return {t.name: t for t in await build_tools(db, api, settings, steps_db=steps_db)}


async def call(tools, tool, clock, **args):
    return await tools[tool].fn(args, clock.now())


def test_write_rule():
    assert not is_write(mcp("fitness_draft_food", READ))
    assert not is_write(mcp("hevy_get_workout"))
    assert is_write(mcp("fitness_log_food", ADDS))
    assert is_write(mcp("fitness_log_feel", {"readOnlyHint": False}))
    assert is_write(mcp("hevy_create_workout"))


async def test_mcp_tools_are_offered_without_set_goal(tools, api):
    assert {n for n in tools if "__" in n} == {"mfp__fitness_get_day", "mfp__fitness_log_food",
                                                "mfp__fitness_get_goal", "hevy__hevy_list_workouts"}
    assert "WRITE" in tools["mfp__fitness_log_food"].description
    assert "WRITE" not in tools["hevy__hevy_list_workouts"].description


async def test_listing_failure_leaves_server_out(db, api, settings, steps_db):
    api.tools = {"hevy": [mcp("hevy_list_workouts")]}
    api.fail.add("list_tools")
    names = {t.name for t in await build_tools(db, api, settings, steps_db=steps_db)}
    assert "query" in names and not any("__" in n for n in names)


async def test_mcp_call_passes_through(tools, api, clock):
    api.tool_results["fitness_get_day"] = {"date": "2026-12-06", "calories": 2100}
    out = await call(tools, "mfp__fitness_get_day", clock, date="2026-12-06")
    assert json.loads(out) == {"date": "2026-12-06", "calories": 2100}
    assert api.calls[-1] == ("fitness_get_day", {"server": "mfp", "args": {"date": "2026-12-06"}})


async def test_identical_write_refused_within_10_minutes(tools, api, clock):
    entry = {"date": "2026-12-07", "food": "oats", "grams": 80}
    sent = lambda: [c for c in api.calls if c[0] == "fitness_log_food"]  # noqa: E731
    await call(tools, "mfp__fitness_log_food", clock, **entry)
    clock.advance(minutes=9)
    out = await call(tools, "mfp__fitness_log_food", clock, **entry)
    assert out.startswith("refused") and len(sent()) == 1
    await call(tools, "mfp__fitness_log_food", clock, **{**entry, "grams": 90})  # different args: sent
    assert len(sent()) == 2
    clock.advance(minutes=2)
    await call(tools, "mfp__fitness_log_food", clock, **entry)  # 11 minutes after the first
    assert len(sent()) == 3


async def test_failed_write_is_not_resent(tools, api, clock):
    api.fail.add("fitness_log_food")
    with pytest.raises(RuntimeError):
        await call(tools, "mfp__fitness_log_food", clock, food="oats")
    assert (await call(tools, "mfp__fitness_log_food", clock, food="oats")).startswith("refused")
    assert len([c for c in api.calls if c[0] == "fitness_log_food"]) == 1


async def test_reads_are_never_refused(tools, api, clock):
    for _ in range(2):
        await call(tools, "mfp__fitness_get_day", clock, date="2026-12-06")
    assert len([c for c in api.calls if c[0] == "fitness_get_day"]) == 2


async def test_query_reads_coach_and_step_db(tools, db, clock):
    db.execute("INSERT INTO profile (key, value, updated_at) VALUES ('height_cm', '180', 'x')")
    assert await call(tools, "query", clock, sql="SELECT key, value FROM profile") == "key|value\nheight_cm|180\n(1 rows)"
    out = await call(tools, "query", clock, sql="SELECT sum(count) AS n FROM health.steps")
    assert out.splitlines()[1] == "120"


async def test_query_caps_rows_and_cannot_write(tools, clock):
    out = await call(tools, "query", clock, sql="WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n "
                                                "WHERE i < 500) SELECT i FROM n")
    assert "(200 rows)" in out and "more than 200 rows" in out
    with pytest.raises(sqlite3.OperationalError):
        await call(tools, "query", clock, sql="DELETE FROM profile")
    with pytest.raises(sqlite3.OperationalError):
        await call(tools, "query", clock, sql="INSERT INTO health.steps VALUES ('a', 'b', 1)")


async def test_python_reads_with_pandas(tools, db, clock):
    db.execute("INSERT INTO weigh_ins (date, weight_kg, synced_at) VALUES ('2026-12-06', 80.5, 'x')")
    code = ("from data import df\nimport numpy as np\n"
            "print(df('SELECT weight_kg FROM weigh_ins').weight_kg.mean())\n"
            "print(int(np.sum(df('SELECT count FROM health.steps')['count'])))")
    assert await call(tools, "python", clock, code=code) == "80.5\n120\n"


async def test_python_cannot_write_the_dbs(tools, db, steps_db, clock):
    code = """
import os, sqlite3
from data import connect
for attempt in (
    lambda: connect().execute("DELETE FROM notes"),
    lambda: sqlite3.connect(os.environ["COACH_DB"]).execute("INSERT INTO notes (text, created_at, updated_at) VALUES ('x', 'x', 'x')"),
    lambda: sqlite3.connect(os.environ["STEPS_DB"]).execute("DELETE FROM steps"),
):
    try:
        attempt()
        print("wrote")
    except sqlite3.OperationalError as exc:
        print("refused:", exc)
"""
    db.execute("INSERT INTO notes (text, created_at, updated_at) VALUES ('keep', 'x', 'x')")
    out = await call(tools, "python", clock, code=code)
    assert out.count("refused:") == 3, out
    assert db.value("SELECT count(*) FROM notes") == 1
    assert sqlite3.connect(steps_db).execute("SELECT count(*) FROM steps").fetchone()[0] == 1


async def test_python_errors_and_timeout(tools, clock, monkeypatch):
    out = await call(tools, "python", clock, code="raise SystemExit('boom')")
    assert out.startswith("exit 1") and "boom" in out
    monkeypatch.setattr("fa_coach2.tools.PYTHON_TIMEOUT", 1)
    assert await call(tools, "python", clock, code="import time; time.sleep(5)") == "killed after 1 s"


async def test_python_gets_no_secrets(tools, clock, monkeypatch):
    monkeypatch.setenv("COACH_TELEGRAM_BOT_TOKEN", "secret")
    out = await call(tools, "python", clock, code="import os; print(os.environ.get('COACH_TELEGRAM_BOT_TOKEN'))")
    assert out == "None\n"


async def test_notes(tools, db, clock):
    assert await call(tools, "note_add", clock, text="no running in December") == "note 1 added"
    await call(tools, "note_edit", clock, id=1, text="no running before January")
    assert db.value("SELECT text FROM notes WHERE id = 1") == "no running before January"
    await call(tools, "note_delete", clock, id=1)
    assert db.value("SELECT count(*) FROM notes") == 0
    assert [r["what"] for r in db.all("SELECT what FROM changes WHERE source = 'coach'")] == ["note"] * 3
    with pytest.raises(ValueError):
        await call(tools, "note_delete", clock, id=1)


async def test_training_plan_set_adds_a_version(tools, db, clock):
    await call(tools, "training_plan_set", clock, text="Mon push, Wed pull")
    await call(tools, "training_plan_set", clock, text="Mon push, Thu pull", why="moved pull")
    assert [r["text"] for r in db.all("SELECT text FROM training_plan ORDER BY id")] == [
        "Mon push, Wed pull", "Mon push, Thu pull"]
    last = db.one("SELECT * FROM changes ORDER BY id DESC LIMIT 1")
    assert (json.loads(last["before"]), last["why"]) == ("Mon push, Wed pull", "moved pull")


async def test_activity_log_adds_to_the_day_target(tools, db, clock):
    targets.set_targets(db, clock.now(), {"base_kcal": 2400, "protein_g_per_kg": 2, "fat_g_per_kg": 0.8},
                        why="start", source="user")
    out = await call(tools, "activity_log", clock, date="2026-12-07", name="Wrestling", kcal=600)
    assert out == "activity 1 logged; 2026-12-07's target is now 3000 kcal"
    change = db.one("SELECT * FROM changes WHERE what = 'activity'")
    assert change["source"] == "coach" and json.loads(change["after"])["kcal"] == 600
    target = json.loads(await call(tools, "day_target", clock, date="2026-12-07"))
    assert target["activities"]["items"] == [{"name": "Wrestling", "kcal": 600}]
    assert json.loads(await call(tools, "day_target", clock))["date"] == "2026-12-07"  # default today


async def test_day_target_without_targets(tools, clock):
    assert await call(tools, "day_target", clock, date="2026-12-07") == "no targets set for that day"


async def test_profile_set_and_remove(tools, db, clock):
    await call(tools, "profile_set", clock, key="height_cm", value=180)
    assert db.value("SELECT value FROM profile WHERE key = 'height_cm'") == "180"
    assert await call(tools, "profile_set", clock, key="height_cm", value=None) == "profile height_cm removed"
    assert db.value("SELECT count(*) FROM profile") == 0
    assert [json.loads(r["after"]) if r["after"] else None for r in db.all(
        "SELECT after FROM changes WHERE what = 'profile.height_cm' ORDER BY id")] == ["180", None]


async def test_measurement_add(tools, db, clock):
    await call(tools, "measurement_add", clock, date="2026-12-07", kind="waist_cm", value=84.5)
    await call(tools, "measurement_add", clock, date="2026-12-07", kind="body_fat_pct", value=15, source="estimate")
    rows = [tuple(r) for r in db.all("SELECT kind, value, source FROM measurements ORDER BY id")]
    assert rows == [("waist_cm", 84.5, "user"), ("body_fat_pct", 15.0, "estimate")]


async def test_tools_through_the_model_loop(tools, db, settings, model, clock):
    agent = Agent(model, db, settings, list(tools.values()))
    model.script(tool_use("note_add", text="hates oats"), tool_use("query", sql="SELECT text FROM notes"),
                 text("Noted."))
    assert await agent.run("remember I hate oats", clock.now()) == "Noted."
    assert model.tool_results(2)[0]["content"] == "text\nhates oats\n(1 rows)"
    offered = {t["name"] for t in model.requests[0]["tools"]}
    assert "mfp__fitness_log_food" in offered and not any("set_goal" in n for n in offered)


async def test_api_client_sends_a_tool_call_once(monkeypatch):
    import httpx

    from fa_coach2.api_client import HttpApiClient

    requests = []

    def handler(request):
        requests.append(json.loads(request.content))
        if len(requests) == 1:
            raise httpx.ReadTimeout("no reply", request=request)
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": {
            "content": [{"type": "text", "text": '{"ok": true}'}], "isError": False}})

    monkeypatch.setattr(httpx, "AsyncHTTPTransport", lambda **kw: httpx.MockTransport(handler))
    client = HttpApiClient("http://api:8000", "http://api:8001")
    with pytest.raises(httpx.ReadTimeout):
        await client.call_tool("mfp", "fitness_log_food", {"food": "oats"})
    assert len(requests) == 1 and requests[0]["params"] == {"name": "fitness_log_food", "arguments": {"food": "oats"}}
    assert await client.call_tool("mfp", "fitness_get_day", {}) == {"ok": True}
