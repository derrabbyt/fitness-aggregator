"""Setup on the web: the `setup` view and its commands, through `Web.handle`
(the route), so bad input shows as a 400. Every edit applies directly and
lands in `changes` with source "web". Today is Mon 7 Dec 2026 09:00; base
2,400 kcal at 80 kg gives the MFP goal P 160 g, C 296 g, F 64 g."""

import json

import pytest

from fa_coach2 import targets
from fa_coach2.web import Web

BASE = {"base_kcal": 2400, "protein_g_per_kg": 2.0, "fat_g_per_kg": 0.8}
API_GOAL = {"calories": 2400, "protein": 160, "carbs": 296, "fat": 64}


@pytest.fixture
def site(db, clock, api, tmp_path):
    async def refresh(now):
        pass

    return Web(db=db, state_dir=tmp_path, refresh=refresh, now=clock.now, api=api)


@pytest.fixture
def stored(db, clock):
    """Targets from 1 Dec, a cut since 16 Nov and a weigh-in."""
    targets.set_targets(db, clock.now().replace(day=1), BASE, why="start", source="migration")
    targets.set_phase(db, clock.now(), "cut", "2026-11-16", -0.5, why="start", source="migration")
    db.execute("INSERT INTO weigh_ins (date, weight_kg, synced_at) VALUES ('2026-12-06', 80, 't')")
    return db


async def get(site) -> dict:
    r = await site.handle("GET", "/api/coach/setup")
    assert r.status_code == 200
    return json.loads(r.body)


async def post(site, name: str, payload: dict, status: int = 200) -> dict:
    r = await site.handle("POST", f"/api/coach/{name}", body=json.dumps(payload).encode())
    out = json.loads(r.body)
    assert r.status_code == status, out
    return out


def web_changes(db) -> list[dict]:
    return [dict(r) for r in db.all("SELECT what, before, after, why FROM changes WHERE source = 'web' ORDER BY id")]


def goal_writes(api) -> list[dict]:
    return [a["args"] for n, a in api.calls if n == "fitness_set_goal"]


# --- the view ------------------------------------------------------------------------


async def test_an_empty_setup(site):
    v = await get(site)

    assert v["today"] == "2026-12-07"
    assert (v["phase"], v["targets"], v["training_plan"]) == (None, None, None)
    assert (v["notes"], v["profile"], v["measurements"], v["changes"]) == ([], [], [], [])


async def test_the_view_shows_everything_stored(site, stored, db):
    db.execute("INSERT INTO training_plan (text, created_at) VALUES ('Mon pull', 'a'), ('Mon pull, Tue push', 'b')")
    db.execute("INSERT INTO notes (text, created_at, updated_at) VALUES ('knee sore', 'x', 'y')")
    db.execute("INSERT INTO profile (key, value, updated_at) VALUES ('height_cm', '183', 'z')")
    db.execute("INSERT INTO measurements (date, kind, value, created_at) VALUES "
               "('2026-11-30', 'waist_cm', 88, 't'), ('2026-12-06', 'waist_cm', 87.5, 't')")

    v = await get(site)

    assert v["phase"] == {"id": 1, "kind": "cut", "start_date": "2026-11-16", "end_date": None,
                          "goal_rate_kg_week": -0.5, "note": None, "week": 4}
    assert v["targets"] == {"valid_from": "2026-12-01", **BASE, "step_goal": 10000, "lifting_kcal": 250,
                            "kcal_per_step_at_70kg": 0.03}
    assert v["training_plan"] == {"text": "Mon pull, Tue push", "updated_at": "b"}
    assert v["notes"] == [{"id": 1, "text": "knee sore", "created_at": "x", "updated_at": "y"}]
    assert v["profile"] == [{"key": "height_cm", "value": "183", "updated_at": "z"}]
    assert [m["date"] for m in v["measurements"]] == ["2026-12-06", "2026-11-30"]
    first = v["changes"][0]
    assert first["what"] == "phase.start" and first["after"]["kind"] == "cut" and first["source"] == "migration"


async def test_the_history_shows_the_last_30_changes(site, db):
    for n in range(35):
        db.execute("INSERT INTO changes (at, what, after, source) VALUES (?, 'note', ?, 'coach')",
                   (f"2026-12-01T09:{n:02d}:00", json.dumps({"n": n})))

    changes = (await get(site))["changes"]

    assert len(changes) == 30
    assert changes[0]["after"] == {"n": 34}


# --- commands ------------------------------------------------------------------------


async def test_changing_targets_applies_and_writes_the_mfp_goal_once(site, stored, db, api):
    api.tool_results["fitness_set_goal"] = {"write": "sent", "stored": API_GOAL, "matches": True}
    targets.set_targets(db, site.now().replace(day=1), {"base_kcal": 2300}, why="x", source="coach")

    v = await post(site, "setup/targets", {"changes": {"base_kcal": 2400, "lifting_kcal": 300}})

    assert v["targets"]["base_kcal"] == 2400 and v["targets"]["lifting_kcal"] == 300
    assert goal_writes(api) == [API_GOAL]
    assert v["mfp_goal"]["status"] == "set"
    assert [(c["what"], c["why"]) for c in web_changes(db)] == [
        ("targets.base_kcal", "set on the web page"), ("targets.lifting_kcal", "set on the web page"),
        ("mfp_goal", "set on the web page")]


async def test_a_target_the_mfp_goal_doesnt_follow_writes_no_goal(site, stored, db, api):
    v = await post(site, "setup/targets", {"changes": {"step_goal": 9000}})

    assert v["targets"]["step_goal"] == 9000
    assert goal_writes(api) == [] and v["mfp_goal"] is None
    assert [c["what"] for c in web_changes(db)] == ["targets.step_goal"]


async def test_starting_and_ending_a_phase(site, stored, db):
    v = await post(site, "setup/phase", {"kind": "maintenance", "start_date": "2026-12-07", "note": "  holidays "})

    assert v["phase"]["kind"] == "maintenance" and v["phase"]["note"] == "holidays" and v["phase"]["week"] == 1
    v = await post(site, "setup/phase/end", {})
    assert v["phase"]["end_date"] == "2026-12-07"
    assert [c["what"] for c in web_changes(db)] == ["phase.end", "phase.start", "phase.end"]


async def test_the_training_plan(site, db):
    v = await post(site, "setup/training-plan", {"text": "Mon pull\nWed push "})
    await post(site, "setup/training-plan", {"text": "Mon pull\nWed push"})  # unchanged: no new row

    assert v["training_plan"]["text"] == "Mon pull\nWed push"
    assert db.value("SELECT count(*) FROM training_plan") == 1
    assert web_changes(db) == [{"what": "training_plan", "before": None, "after": '"Mon pull\\nWed push"',
                                "why": "set on the web page"}]


async def test_notes_add_edit_delete(site, db):
    v = await post(site, "setup/notes/add", {"text": "knee sore"})
    nid = v["notes"][0]["id"]
    v = await post(site, "setup/notes/edit", {"id": nid, "text": "knee fine again"})
    assert v["notes"][0]["text"] == "knee fine again"
    v = await post(site, "setup/notes/delete", {"id": nid})

    assert v["notes"] == []
    assert [(c["what"], c["before"], c["after"]) for c in web_changes(db)] == [
        ("note", None, json.dumps({"id": nid, "text": "knee sore"})),
        ("note", json.dumps({"id": nid, "text": "knee sore"}), json.dumps({"id": nid, "text": "knee fine again"})),
        ("note", json.dumps({"id": nid, "text": "knee fine again"}), None)]


async def test_profile_set_and_remove(site, db):
    v = await post(site, "setup/profile", {"key": "height_cm", "value": 183})
    assert v["profile"][0]["value"] == "183"
    v = await post(site, "setup/profile", {"key": "height_cm", "value": ""})

    assert v["profile"] == []
    assert [(c["what"], c["before"], c["after"]) for c in web_changes(db)] == [
        ("profile.height_cm", None, '"183"'), ("profile.height_cm", '"183"', None)]


async def test_adding_a_measurement(site, db):
    v = await post(site, "setup/measurements/add", {"date": "2026-12-06", "kind": "waist_cm", "value": 87.5})

    assert [(m["date"], m["kind"], m["value"], m["source"]) for m in v["measurements"]] == [
        ("2026-12-06", "waist_cm", 87.5, "user")]
    assert [c["what"] for c in web_changes(db)] == ["measurement"]


# --- bad input -----------------------------------------------------------------------


@pytest.mark.parametrize("name, payload", [
    ("setup/targets", {}),
    ("setup/targets", {"changes": {"wrestling_kcal": 400}}),
    ("setup/targets", {"changes": {"base_kcal": "lots"}}),
    ("setup/targets", {"changes": {"base_kcal": -1}}),
    ("setup/targets", {"changes": {"step_goal": 9000.5}}),
    ("setup/targets", {"changes": {"step_goal": 9000}}),  # no targets yet: the first need base and macros
    ("setup/phase", {"kind": "shred", "start_date": "2026-12-07"}),
    ("setup/phase", {"kind": "cut", "start_date": "soon"}),
    ("setup/phase", {"kind": "cut", "start_date": "2026-12-07", "goal_rate_kg_week": "fast"}),
    ("setup/phase/end", {}),  # none running
    ("setup/training-plan", {"text": 5}),
    ("setup/notes/add", {"text": "  "}),
    ("setup/notes/edit", {"id": 1}),
    ("setup/profile", {"key": "", "value": "x"}),
    ("setup/measurements/add", {"date": "2026-12-06", "kind": "biceps_cm", "value": 40}),
    ("setup/measurements/add", {"date": "2026-12-06", "kind": "waist_cm", "value": 0}),
    ("setup/measurements/add", {"date": "yesterday", "kind": "waist_cm", "value": 87}),
])
async def test_bad_input_is_refused_and_changes_nothing(site, db, api, name, payload):
    out = await post(site, name, payload, status=400)

    assert out["error"]
    assert db.value("SELECT count(*) FROM changes") == 0 and api.calls == []


async def test_an_unknown_note_is_not_found(site):
    out = await post(site, "setup/notes/delete", {"id": 99}, status=404)

    assert out == {"error": "There is no note 99."}


async def test_without_an_api_targets_still_apply(db, clock, tmp_path):
    async def refresh(now):
        pass

    site = Web(db=db, state_dir=tmp_path, refresh=refresh, now=clock.now)

    v = await post(site, "setup/targets", {"changes": BASE})

    assert v["targets"]["base_kcal"] == 2400 and v["mfp_goal"] is None


async def test_the_messages_switch_off_and_on_from_the_web(site, db):
    v = await get(site)
    assert v["messages"] == {"daily": {"enabled": True, "time": "20:30"},
                             "weekly": {"enabled": True, "when": "sun 18:00"}}

    v = await post(site, "setup/messages", {"daily": False})
    assert v["messages"]["daily"]["enabled"] is False and v["messages"]["weekly"]["enabled"] is True
    assert db.value("SELECT value FROM profile WHERE key = 'daily_message'") == "off"

    v = await post(site, "setup/messages", {"daily": True, "weekly": False})
    assert (v["messages"]["daily"]["enabled"], v["messages"]["weekly"]["enabled"]) == (True, False)
    assert db.value("SELECT value FROM profile WHERE key = 'daily_message'") is None

    await post(site, "setup/messages", {"daily": "no"}, status=400)
