"""Your requests: warn, apply on a tap (coach-control ticket 01).

A proposal the user asked for (`user_request`, `user_counter`) is never
blocked by a guardrail: the rules it breaks are stored as the coach's advice,
the card lists them under "The coach advises against", and one tap applies
it. The coach's own weekly proposals still block. Only arithmetic stays hard:
carbs >= 0 and a target above 0; when protein and fat alone exceed the
rest-day target, the result offers options instead of a dead end.

Worked example (test_weekly_checkin / test_proposals, weeks just below the
band): the reverse starts Mon 9 Nov 2026 at 2300 kcal on average (base 2536,
surplus -236, a rest day 2300, no counted activity expected).

Arithmetic, on Tue 8 Dec (macros at the W49 trend weight 81.9 kg): protein
2.0 x 81.9 = 163.8 g = 655.2 kcal, fat 0.9 x 81.9 = 73.71 g = 663.39 kcal,
so the rest day needs at least 1318.59 kcal before carbs go below 0. -1100
puts it at 1200. The largest decrease that fits is -981 (1319 kcal); with fat
at the reverse's floor (0.8 x 81.9 = 65.52 g = 589.68 kcal) the floor is
1244.88 kcal, so -1055 fits there.

Phase start (test_cut's diet history, 80.5 kg): an aggressive cut (-1000) from
a 2200 maintenance is a 1200 kcal rest day; protein 2.5 x 80.5 = 201.25 g =
805 kcal and fat at the cut's floor 0.6 x 80.5 = 48.3 g = 434.7 kcal need
1239.7. The largest deficit that fits is 960 (2200 - 1239.7 = 960.3):
conservative (500) and moderate (750) fit; fat is already at its floor.
"""

from fa_coach import phases, proposals
from fakes import reply, tool_call
from test_cut import collect_cut
from test_phase_start import diet_history  # noqa: F401
from test_proposals import goal_writes, last_card, report_input, two_c_weeks
from test_weekly_checkin import at, below_band, check_in, phase, three_weeks, verdict  # noqa: F401


def tool_result(model):
    return model.results(len(model.requests) - 2)[0]


def advice(result: dict) -> list[str]:
    return [a["violation"] for a in result["advice"]]


async def test_a_request_breaking_every_rule_opens_a_card_with_all_of_them_as_advice(phase, api, clock, model,
                                                                                  outbox, below_band):
    await three_weeks(phase, api, clock, model)
    await check_in(phase, clock, model, "2026-11-30", verdict("2026-W48", scenario="C", direction="increase"))
    clock.current = at("2026-11-30", 12)
    outbox.clear()

    model.script(tool_call("propose_change", type="calorie_change", delta_kcal=300, reason="User wants more food.",
                           source="user_request"), reply("Sent you a card; I'd wait, but it's your call."))
    await phase.on_message("go up 300, I still want it")

    result = tool_result(model).content
    assert result["status"] == "open"
    assert advice(result) == ["exceeds_max_change", "lockout", "confirmation_not_met"]
    assert phase.skills.errors({k: v for k, v in result.items() if k != "referenced"}, "proposal") == []
    card = [m for m in outbox.sent if m.buttons][-1]
    assert [b.action for row in card.buttons for b in row] == ["approve_proposal", "reject_proposal",
                                                                "counter_proposal"]
    assert "The coach advises against" in card.text
    assert "±200 kcal" in card.text and "Mon 07 Dec" in card.text
    assert phases.targets(phase, clock.now().date())["avg_daily_target_kcal"] == 2300  # nothing before the tap

    await phase.on_button("approve_proposal", result["id"], at("2026-11-30", 13))
    await phase.on_button("approve_proposal", result["id"], at("2026-11-30", 13, 1))

    assert phases.targets(phase, clock.now().date())["avg_daily_target_kcal"] == 2600
    assert [g["kcal"] for g in goal_writes(api)] == [2600]
    assert proposals.get(phase, result["id"])["status"] == "approved"


async def test_a_counter_over_the_max_replaces_the_proposal_with_a_card_and_advice(phase, api, clock, model, outbox):
    await two_c_weeks(phase, api, clock, model)
    report = last_card(outbox)
    pid = report.buttons[0][2].ref_id
    await phase.on_button("counter_proposal", pid, at("2026-12-07", 10))

    await phase.on_message("+300")

    counter = proposals.listing(phase, "open")[0]
    assert (counter["counter_of"], counter["delta_kcal"]) == (pid, 300)
    assert advice(counter) == ["exceeds_max_change"]
    assert proposals.get(phase, pid)["status"] == "superseded"
    card = outbox.sent[-1]
    assert card.buttons and "The coach advises against" in card.text and "±200 kcal" in card.text


async def test_the_weekly_decisions_own_proposal_still_blocks(phase, api, clock, model, outbox, below_band):
    await three_weeks(phase, api, clock, model)
    await check_in(phase, clock, model, "2026-11-30", verdict(
        "2026-W48", scenario="C", direction="increase",
        proposal={"type": "calorie_change", "delta_kcal": 100, "size": "small", "reason": "Gaining below the band.",
                  "is_phase_first_change": False, "returning_rejected_proposal_id": None}))

    result = report_input(model)["proposal_result"]
    assert result["status"] == "blocked_by_guardrail"
    assert result["guardrail"]["violations"] == ["lockout", "confirmation_not_met"]
    assert result["advice"] == []
    assert last_card(outbox).buttons == ()


async def request(coach, clock, model, **args) -> dict:
    clock.current = at("2026-12-08", 12)
    model.script(tool_call("propose_change", reason="User asked.", source="user_request", **args), reply("OK."))
    await coach.on_message("cut it right down")
    return tool_result(model)


async def test_protein_and_fat_above_the_rest_day_return_options_not_a_card(phase, api, clock, model, outbox,
                                                                          below_band):
    await two_c_weeks(phase, api, clock, model)
    outbox.clear()

    result = await request(phase, clock, model, type="calorie_change", delta_kcal=-1100)

    assert not result.is_error
    content = result.content
    assert content["status"] == "blocked_by_guardrail"
    assert "invalid_values" in content["guardrail"]["violations"]
    assert [{k: o.get(k) for k in ("option", "delta_kcal", "fat_g_per_kg")} for o in content["options"]] == [
        {"option": "smaller_change", "delta_kcal": -981, "fat_g_per_kg": None},
        {"option": "fat_at_floor", "delta_kcal": -1055, "fat_g_per_kg": 0.8},
    ]
    assert all(o["text"] for o in content["options"])
    assert not [m for m in outbox.sent if m.buttons]
    assert phases.targets(phase, clock.now().date())["avg_daily_target_kcal"] == 2300


async def test_fat_at_its_floor_is_offered_as_is_when_the_change_fits_there(phase, api, clock, model, outbox,
                                                                          below_band):
    await two_c_weeks(phase, api, clock, model)

    result = await request(phase, clock, model, type="calorie_change", delta_kcal=-1000)

    options = result.content["options"]
    assert [(o["option"], o["delta_kcal"]) for o in options] == [("smaller_change", -981), ("fat_at_floor", -1000)]


async def test_an_aggressive_cut_without_room_for_carbs_returns_options_at_phase_start(diet_history, model, outbox):
    result = await collect_cut(diet_history, model, cut_level="aggressive", maintenance_estimate_kcal=2200)

    assert not result.is_error, result.content
    content = result.content
    assert content["previewed"] is False and "carbs" in content["problem"]
    assert [{k: o.get(k) for k in ("option", "deficit_kcal", "levels_that_fit")} for o in content["options"]] == [
        {"option": "smaller_deficit", "deficit_kcal": 960, "levels_that_fit": ["conservative", "moderate"]}]
    assert not [m for m in outbox.sent if m.buttons]
    assert phases.pending_setup(diet_history) is None
