"""Proposals: created (superseding the open one), applied once by a tap or a
yes in chat (also adjusted), declined, set directly. Base 2,400 kcal at
80 kg: P 160 g, C 296 g, F 64 g; base 2,300: C 271 g."""

import datetime
import json

import pytest

from fa_coach2 import proposals, targets
from fa_coach2.coach import Coach
from fa_coach2.main import build_agent, wire_buttons
from fa_coach2.tools_proposals import build_proposal_tools
from tests2.fakes import TZ, FakeOutbox, text, tool_use

NOW = datetime.datetime(2026, 12, 7, 9, 0, tzinfo=TZ)
LATER = NOW + datetime.timedelta(minutes=5)
CALC = {"inputs": {"trend_kg_week": -0.2}, "result": 2300}


def set_reply(kcal=2300, carbs=271) -> dict:
    stored = {"calories": kcal, "protein": 160, "carbs": carbs, "fat": 64}
    return {"write": "sent", "stored": stored, "matches": True, "error": None}


@pytest.fixture
def setup(db, api):
    targets.set_targets(db, NOW - datetime.timedelta(days=7),
                        {"base_kcal": 2400, "protein_g_per_kg": 2.0, "fat_g_per_kg": 0.8}, why="start", source="web")
    db.execute("INSERT INTO weigh_ins (date, weight_kg, synced_at) VALUES ('2026-12-06', 80, 't')")
    api.tool_results["fitness_set_goal"] = set_reply()
    return db


def goal_writes(api) -> list[dict]:
    return [a["args"] for n, a in api.calls if n == "fitness_set_goal"]


def status(db, pid) -> str:
    return db.value("SELECT status FROM proposals WHERE id = ?", (pid,))


def base(db) -> float:
    return targets.targets_on(db, NOW.date())["base_kcal"]


def test_create_supersedes_the_open_proposal(setup):
    first = proposals.create(setup, NOW, "Base to 2,300", {"targets": {"base_kcal": 2300}}, CALC)
    second = proposals.create(setup, LATER, "Base to 2,350", {"targets": {"base_kcal": 2350}})

    assert status(setup, first) == "superseded" and status(setup, second) == "open"
    p = proposals.get(setup, first)
    assert p["decided_at"] == LATER.isoformat(timespec="seconds") and p["calculation"] == CALC


@pytest.mark.parametrize("changes, error", [
    ({}, "non-empty"),
    ({"mfp_goal": {"kcal": 2000}}, "unknown change kinds"),
    ({"targets": {"maintenance": 2500}}, "unknown target fields"),
    ({"targets": {"base_kcal": "2300"}}, "positive number"),
    ({"targets": {"base_kcal": -5}}, "positive number"),
    ({"phase_start": {"kind": "shred", "start_date": "2027-01-04"}}, "kind must be one of"),
    ({"phase_start": {"kind": "cut", "start_date": "next monday"}}, "YYYY-MM-DD"),
    ({"phase_end": {"end_date": "2027-13-01"}}, "YYYY-MM-DD"),
])
def test_invalid_changes_are_rejected_up_front(setup, changes, error):
    with pytest.raises(ValueError, match=error):
        proposals.create(setup, NOW, "x", changes)
    assert setup.value("SELECT count(*) FROM proposals") == 0


async def test_button_applies_once_on_a_double_tap(setup, api, model, settings):
    outbox = FakeOutbox()
    coach = Coach(setup, api, build_agent(model, setup, settings, []), settings, outbox)
    wire_buttons(coach)
    pid = proposals.create(setup, NOW, "Base to 2,300", {"targets": {"base_kcal": 2300}}, CALC)

    await coach.on_button(f"apply:{pid}", LATER)
    await coach.on_button(f"apply:{pid}", LATER)

    first, second = outbox.texts()
    assert "Applied proposal" in first and "base_kcal 2,400 → 2,300" in first and "now shows" in first
    assert second == f"Proposal {pid} is already approved; nothing changed."
    assert status(setup, pid) == "approved" and base(setup) == 2300
    assert setup.value("SELECT count(*) FROM targets") == 2
    rows = setup.all("SELECT what, before, after, source FROM changes WHERE proposal_id = ? ORDER BY id", (pid,))
    assert [(r["what"], r["source"]) for r in rows] == [("targets.base_kcal", "user"), ("mfp_goal", "user")]
    assert goal_writes(api) == [{"calories": 2300, "protein": 160, "carbs": 271, "fat": 64}]
    stored = [json.loads(r["content"])[0]["text"] for r in setup.all("SELECT content FROM messages WHERE role = 'assistant'")]
    assert stored == [f"[Apply button tapped] {first}", f"[Apply button tapped] {second}"]


async def test_apply_on_a_non_open_proposal_does_nothing(setup, api):
    pid = proposals.create(setup, NOW, "Base to 2,300", {"targets": {"base_kcal": 2300}})
    proposals.decline(setup, NOW, pid)

    out = await proposals.apply(setup, api, LATER, pid)

    assert out == f"Proposal {pid} is already declined; nothing changed."
    assert await proposals.apply(setup, api, LATER, 99) == "There's no proposal 99."
    assert base(setup) == 2400 and goal_writes(api) == []


async def test_reply_approval_with_adjusted_values_through_the_agent(setup, api, model, settings):
    outbox = FakeOutbox()
    tools = build_proposal_tools(setup, api, outbox)
    agent = build_agent(model, setup, settings, tools)
    api.tool_results["fitness_set_goal"] = set_reply(2200, 246)
    model.script(
        tool_use("propose", text="Base 2,400 → 2,300: the trend is flat.",
                 changes={"targets": {"base_kcal": 2300}}, calculation=CALC),
        text("Sent."),
        tool_use("apply_proposal", id=1, changes={"targets": {"base_kcal": 2200}}),
        text("Done: base 2,200."))

    await agent.run("how's the week?", NOW)
    assert outbox.sent == [("Base 2,400 → 2,300: the trend is flat.", [("✅ Apply", "apply:1")])]
    await agent.run("ok but 100 less", LATER)

    assert "base_kcal 2,400 → 2,200" in model.tool_results(3)[0]["content"]
    p = proposals.get(setup, 1)
    assert p["status"] == "approved" and p["changes"] == {"targets": {"base_kcal": 2200}}
    assert base(setup) == 2200 and [w["calories"] for w in goal_writes(api)] == [2200]


async def test_adjusted_changes_are_validated_before_claiming(setup, api):
    pid = proposals.create(setup, NOW, "Base to 2,300", {"targets": {"base_kcal": 2300}})
    with pytest.raises(ValueError):
        await proposals.apply(setup, api, LATER, pid, {"targets": {"base": 2200}})
    assert status(setup, pid) == "open"


def test_decline_records_the_reason(setup):
    pid = proposals.create(setup, NOW, "Base to 2,300", {"targets": {"base_kcal": 2300}})

    assert proposals.decline(setup, LATER, pid, "holidays coming") == f"Proposal {pid} declined."
    assert proposals.decline(setup, LATER, pid) == f"Proposal {pid} is already declined."

    assert status(setup, pid) == "declined" and base(setup) == 2400
    row = setup.one("SELECT why, source FROM changes WHERE proposal_id = ?", (pid,))
    assert (row["why"], row["source"]) == ("holidays coming", "user")


async def test_phase_start_via_proposal(setup, api):
    setup.execute("INSERT INTO phases (kind, start_date, created_at) VALUES ('maintenance', '2026-11-01', 't')")
    pid = proposals.create(setup, NOW, "Start a cut on Jan 4", {"phase_start": {
        "kind": "cut", "start_date": "2027-01-04", "goal_rate_kg_week": -0.5}})

    out = await proposals.apply(setup, api, LATER, pid)

    assert out == f"✅ Applied proposal {pid}: cut phase from 2027-01-04."
    assert targets.phase_on(setup, "2027-01-04")["kind"] == "cut"
    assert targets.phase_on(setup, "2027-01-03")["end_date"] == "2027-01-03"
    whats = [r[0] for r in setup.all("SELECT what FROM changes WHERE proposal_id = ? ORDER BY id", (pid,))]
    assert whats == ["phase.end", "phase.start"] and goal_writes(api) == []  # no MFP goal for a phase alone


async def test_a_phase_that_cant_start_leaves_the_proposal_open(setup, api):
    setup.execute("INSERT INTO phases (kind, start_date, created_at) VALUES ('maintenance', '2026-12-01', 't')")
    pid = proposals.create(setup, NOW, "Cut", {"phase_start": {"kind": "cut", "start_date": "2026-11-01"}})

    with pytest.raises(ValueError, match="stays open"):
        await proposals.apply(setup, api, LATER, pid)
    assert status(setup, pid) == "open"


async def test_set_directly_applies_at_once(setup, api, model, settings):
    old = proposals.create(setup, NOW, "Steps to 9,000", {"targets": {"step_goal": 9000}})
    tools = {t.name: t for t in build_proposal_tools(setup, api, FakeOutbox())}

    out = await tools["set_directly"].fn({"changes": {"targets": {"base_kcal": 2300, "lifting_kcal": 250}},
                                          "why": "set my base to 2300"}, LATER)

    assert "Applied proposal" in out and "now shows" in out
    new = setup.one("SELECT * FROM proposals ORDER BY id DESC LIMIT 1")
    assert new["status"] == "approved" and new["text"] == "Direct instruction: set my base to 2300"
    assert status(setup, old) == "superseded"
    assert base(setup) == 2300 and targets.targets_on(setup, NOW.date())["lifting_kcal"] == 250
    assert len(goal_writes(api)) == 1
