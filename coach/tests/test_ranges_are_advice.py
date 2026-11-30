"""The user's values are never blocked by ranges (coach-control review). A
value outside its sensible range (the phase_setup schema's `advised`, the
phase's fat and week-1 increase ranges, a cut's maximum deficit) is advice:
listed on the card or the preview and in the tool's result, never a refusal,
at phase start, mid-phase in chat and on the web. Only the arithmetic stays
hard: the value's type, a positive number where one is needed, a discount of
0 or more, and room for carbs.

The reverse of test_weekly_checkin starts Mon 9 Nov 2026 (maintenance 2536,
2300 a day); the cut of test_cut (moderate, 1786 a day) and its diet history
(maintenance 2536, 80.5 kg).
"""

from fa_coach import phases, proposals
from fakes import reply, tool_call, tool_calls
from test_cut import collect_cut, cut_phase  # noqa: F401
from test_phase_start import CLASSES, SETUP, card, diet_history  # noqa: F401
from test_setup_change import WED, card_of, record
from test_weekly_checkin import at, phase  # noqa: F401


def advice_texts(result) -> list[str]:
    return [a["text"] for a in result.content.get("advice", [])]


# --- phase start --------------------------------------------------------------------------


async def test_at_phase_start_values_outside_their_ranges_are_recorded_with_advice(diet_history, model):
    model.script(reply("Setup started."))
    await diet_history.on_message("start reverse")
    start = len(model.requests)
    model.script(
        tool_calls(
            ("record_setup_value", {"key": "fat_g_per_kg_start", "value": 1.3}),  # above the phase's max
            ("record_setup_value", {"key": "week1_increase_kcal", "value": 600}),  # outside 300..400
            ("record_setup_value", {"key": "run_kcal_discount", "value": 1.5}),  # above 1
            ("record_setup_value", {"key": "starting_calories_kcal", "value": 700}),  # below 800
            ("record_setup_value", {"key": "run_kcal_discount", "value": -0.1}),  # the math: hard
            ("record_setup_value", {"key": "maintenance_estimate_kcal", "value": 0}),  # the math: hard
            ("record_setup_value", {"key": "logistics.weekly_checkin", "value": "Sunday evening"}),  # the type
        ),
        reply("Noted, with my advice."),
    )

    await diet_history.on_message("fat 1.3; +600; discount 1.5; I ate 700; then -0.1; maintenance 0; sunday evening")

    results = model.results(start)
    assert [r.is_error for r in results] == [False, False, False, False, True, True, True]
    assert advice_texts(results[0]) == ["Fat 1.3 g/kg is outside this phase's 0.8–1 g/kg"]
    assert advice_texts(results[1]) == ["Week-1 increase 600 kcal is outside this phase's 300–400 kcal"]
    assert advice_texts(results[2]) == ["Run kcal discount 1.5 is outside the sensible range (above 0 and at most 1)"]
    assert advice_texts(results[3]) == ["Starting calories 700 kcal is outside the sensible range (800–6,000)"]
    model.script(reply("ok"))
    await diet_history.on_message("what's left?")
    recorded = model.requests[-1].input["setup"]["recorded"]
    assert (recorded["fat_g_per_kg_start"], recorded["week1_increase_kcal"], recorded["run_kcal_discount"]) == (
        1.3, 600, 1.5)


async def test_the_preview_lists_the_advice_and_the_phase_can_start_with_it(diet_history, model, outbox):
    model.script(reply("Here is what I read."))
    await diet_history.on_message("start reverse")
    values = {**SETUP, "run_kcal_discount": 1.5, "step_goal": 500}
    calls = [("classify_exercises", {"exercises": CLASSES})]
    calls += [("record_setup_value", {"key": k, "value": v}) for k, v in values.items()]
    model.script(tool_calls(*calls), tool_call("start_phase"), reply("Preview below."))
    await diet_history.on_message("my values")

    preview = model.results(len(model.requests) - 2)[0].content
    assert preview["advice"] == ["Run kcal discount 1.5 is outside the sensible range (above 0 and at most 1)",
                                 "Step goal 500 steps is outside the sensible range (1,000–40,000)"]
    text = card(outbox).text
    assert "The coach advises against it:\n- Run kcal discount 1.5 is outside" in text
    confirm = card(outbox).buttons[0][0]
    await diet_history.on_button(confirm.action, confirm.ref_id)
    assert phases.params(diet_history)["activity"]["run_kcal_discount"] == 1.5


async def test_a_goal_needing_more_than_the_cuts_maximum_gets_that_deficit_with_advice(diet_history, model, outbox):
    """80.5 -> 74 kg in 6 weeks needs 6.5 x 7500 / 42 = 1161 -> 1160 kcal a day,
    above the cut's maximum of 1000: the goal's deficit (2536 - 1160 = 1376 a
    day, room for carbs above protein + fat's 1240), with the advice."""
    result = await collect_cut(diet_history, model, goal={"weight_kg": 74, "date": "2026-12-21"})

    assert not result.is_error, result.content
    plan = result.content["cut"]
    assert (plan["deficit_kcal"], plan["goal"]["needed_deficit_kcal"], plan["goal"]["above_max"]) == (1160, 1160, True)
    assert result.content["average_daily_target_kcal"] == 2536 - 1160
    advice = "A deficit of 1,160 kcal a day is more than the cut's maximum of 1,000 kcal"
    assert any(a.startswith(advice) for a in result.content["advice"])
    assert advice in card(outbox).text


# --- mid-phase ----------------------------------------------------------------------------


async def test_a_run_discount_above_one_opens_a_card_with_the_range_as_advice(phase, clock, model, outbox):
    result = await record(phase, model, clock, "run_kcal_discount", 1.5, at("2026-11-16", 12))

    assert not result.is_error, result.content
    proposal = result.content["proposal"]
    assert (proposal["type"], proposal["status"]) == ("calibration_change", "open")
    assert [a["violation"] for a in proposal["advice"]] == ["out_of_range"]
    assert "Run kcal discount 1.5 is outside the sensible range (above 0 and at most 1)" in \
        proposal["advice"][0]["text"]
    text = card_of(outbox, proposal["id"]).text
    assert "The coach advises against it:\n- Run kcal discount 1.5 is outside" in text


async def test_a_negative_discount_is_still_refused(phase, clock, model, outbox):
    result = await record(phase, model, clock, "run_kcal_discount", -0.5, at("2026-11-16", 12))

    assert result.is_error and "run_kcal_discount" in result.content["error"]
    assert proposals.open_proposals(phase) == [] and not [m for m in outbox.sent if m.buttons]


async def test_a_value_that_moves_no_targets_applies_with_the_advice_in_the_result(phase, clock, model, outbox):
    result = await record(phase, model, clock, "block_weeks", 20, at("2026-11-16", 12))

    assert not result.is_error, result.content
    assert result.content["updated"] == {"block_weeks": 20}
    assert advice_texts(result) == ["Training block 20 weeks is outside the sensible range (2–12)"]
    assert phases.params(phase)["reviews"]["block_weeks"] == 20


async def test_a_cut_goal_past_the_maximum_mid_phase_is_a_card_with_advice(cut_phase, clock, model, outbox):
    """Wed 18 Nov, trend 79.5 kg -> 74 kg by 23 Dec (5 weeks): 5.5 x 7500 / 35 =
    1179 -> 1180 kcal a day, more than the cut's 1000: no cap, advice."""
    result = await record(cut_phase, model, clock, "goal", {"weight_kg": 74, "date": "2026-12-23"}, WED)

    assert not result.is_error, result.content
    proposal = result.content["proposal"]
    assert proposal["new_values"]["deficit_kcal"] == 1180
    assert any("more than the cut's maximum of 1,000 kcal" in a["text"] for a in proposal["advice"])


async def test_the_web_sends_an_out_of_range_value_with_the_advice(phase, clock, outbox):
    clock.current = at("2026-11-16", 12)

    result = await phase.command("setup/phase-value", {"key": "maintenance_estimate_kcal", "value": 900})

    assert result["outcome"]["status"] == "sent"
    assert result["outcome"]["advice"] == [
        "Maintenance estimate 900 kcal is outside the sensible range (1,000–7,000)"]
    assert "The coach advises against it: Maintenance estimate 900 kcal" in result["outcome"]["message"]
