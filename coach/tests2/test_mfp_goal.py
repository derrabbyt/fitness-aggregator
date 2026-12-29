"""The MFP goal = the base target (rest day at the step goal), written once
per change, read back once, never retried. Base 2,400 kcal at 80 kg:
P 160 g, C 296 g, F 64 g (see test_targets.py)."""

import datetime
import json

import pytest

from fa_coach2 import mfp_goal, targets
from tests2.fakes import TZ

NOW = datetime.datetime(2026, 12, 7, 9, 0, tzinfo=TZ)
GOAL = {"kcal": 2400, "protein_g": 160, "carbs_g": 296, "fat_g": 64}
API_GOAL = {"calories": 2400, "protein": 160, "carbs": 296, "fat": 64}
OLD = {"calories": 2200, "protein": 150, "carbs": 260, "fat": 70}


@pytest.fixture
def setup(db):
    targets.set_targets(db, NOW, {"base_kcal": 2400, "protein_g_per_kg": 2.0, "fat_g_per_kg": 0.8},
                        why="start", source="web")
    db.execute("INSERT INTO weigh_ins (date, weight_kg, synced_at) VALUES ('2026-12-06', 80, 't')")
    return db


def writes(api) -> list[dict]:
    return [a["args"] for n, a in api.calls if n == "fitness_set_goal"]


def reply(write="sent", stored=API_GOAL, matches=True, error=None) -> dict:
    return {"write": write, "stored": stored, "matches": matches, "error": error}


async def test_base_goal_is_written_once(setup, api):
    api.tool_results["fitness_set_goal"] = reply()

    result = await mfp_goal.set_base_goal(setup, api, NOW, why="new base", source="coach")
    again = await mfp_goal.set_base_goal(setup, api, NOW, why="new base", source="coach")  # double tap

    assert writes(api) == [API_GOAL] and again is None
    assert [n for n, _ in api.calls] == ["fitness_set_goal"]  # the api read it back itself
    assert result["status"] == "set" and result["requested"] == GOAL and result["key"].startswith("targets:")
    assert "now shows" in mfp_goal.describe(result)
    row = setup.one("SELECT * FROM changes WHERE what = 'mfp_goal'")
    assert json.loads(row["after"])["status"] == "set" and row["why"] == "new base"


async def test_a_new_targets_row_writes_again(setup, api):
    api.tool_results["fitness_set_goal"] = reply()
    await mfp_goal.set_base_goal(setup, api, NOW)
    targets.set_targets(setup, NOW, {"base_kcal": 2500}, why="more", source="user")

    await mfp_goal.set_base_goal(setup, api, NOW)

    assert [w["calories"] for w in writes(api)] == [2400, 2500]


async def test_read_back_mismatch_is_not_set_and_not_retried(setup, api):
    api.tool_results["fitness_set_goal"] = reply(write="rejected", stored=OLD, matches=False, error="MFP answered 500")

    result = await mfp_goal.set_once(setup, api, "proposal:1", GOAL, NOW)
    assert await mfp_goal.set_once(setup, api, "proposal:1", GOAL, NOW) is None

    assert len(writes(api)) == 1
    assert result["status"] == "not_set" and result["stored"]["kcal"] == 2200
    assert "won't retry" in mfp_goal.describe(result) and "2,200 kcal" in mfp_goal.describe(result)
    assert mfp_goal.get(setup, "proposal:1")["status"] == "not_set"


async def test_a_calorie_mismatch_is_never_set(setup, api):
    api.tool_results["fitness_set_goal"] = reply(stored={**API_GOAL, "calories": 2300}, matches=False)
    assert (await mfp_goal.set_once(setup, api, "k", GOAL, NOW))["status"] == "not_set"


async def test_macros_in_mfps_percent_steps_count_as_set(setup, api):
    api.tool_results["fitness_set_goal"] = reply(stored={**API_GOAL, "carbs": 300, "fat": 62}, matches=False)
    result = await mfp_goal.set_once(setup, api, "k", GOAL, NOW)
    assert result["status"] == "set" and result["macros_rounded"]


async def test_lost_reply_is_read_back_once(setup, api):
    api.fail.add("fitness_set_goal")
    api.tool_results["fitness_get_goal"] = {"goal": API_GOAL}

    result = await mfp_goal.set_once(setup, api, "k", GOAL, NOW)

    assert [n for n, _ in api.calls] == ["fitness_set_goal", "fitness_get_goal"]
    assert result["status"] == "set" and result["write"] == "no_reply"


async def test_lost_reply_and_old_goal_is_uncertain(setup, api):
    api.fail.add("fitness_set_goal")
    api.tool_results["fitness_get_goal"] = {"goal": OLD}

    result = await mfp_goal.set_once(setup, api, "k", GOAL, NOW)

    assert result["status"] == "uncertain" and "couldn't check" in mfp_goal.describe(result)
    assert len(writes(api)) == 1


async def test_refused_before_sending_is_not_set(setup, api):
    api.tool_results["fitness_set_goal"] = reply(write="not_sent", stored=None, matches=None, error="no MFP session")
    result = await mfp_goal.set_once(setup, api, "k", GOAL, NOW)
    assert result["status"] == "not_set" and "nothing sent" in mfp_goal.describe(result)


async def test_no_goal_without_a_weigh_in(db, api):
    targets.set_targets(db, NOW, {"base_kcal": 2400, "protein_g_per_kg": 2.0, "fat_g_per_kg": 0.8},
                        why="start", source="web")
    assert await mfp_goal.set_base_goal(db, api, NOW) is None and api.calls == []
