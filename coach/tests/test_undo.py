"""Undo anything the coach recorded (coach-control ticket 03): a baseline
reset is removed by saying so (`unmark_baseline_reset`, web `lift/unreset`)
and the lift is judged again without it; "Not a reset" also removes a reset
recorded earlier for that session; a reset is stored once per exercise and
day; an extra session is deleted; a setup change goes back to the value
before (`revert_setup_value`, web `setup/revert`). None of these move targets,
so they apply without a tap.

The reverse of test_weekly_checkin starts Mon 9 Nov 2026, with a bench
history of 80 x 5 on 10 Oct (see test_training_feedback).
"""

import datetime

from fa_coach import phases, progression
from fakes import reply, reply_json, session, tool_calls
from test_proposals import request
from test_training_feedback import at, bench, lifted, message, reset_question
from test_weekly_checkin import phase  # noqa: F401

D = datetime.date


async def said(coach, model, text: str, *calls: tuple[str, dict]) -> list:
    """The user says `text`; the model makes `calls` one after the other. Returns the tool results."""
    start = len(model.requests)
    model.script(*(tool_calls(call) for call in calls), reply("Done."))
    await coach.on_message(text)
    return [r for n in range(len(calls)) for r in model.results(start + n)]


def bench_status(coach, session_id: str) -> tuple[str, str | None]:
    ex = progression.session(coach, session_id)["exercises"][0]
    return ex["status"], ex["not_judged_reason"]


async def bench_week(coach, api, clock, model) -> None:
    """80 x 5 on 10 Nov (after a break: no feedback), 11 Nov and 85 x 5 on 12 Nov."""
    model.script(reply_json(message(send=False)), reply_json(message(send=False)))
    await lifted(coach, api, clock, "2026-11-12", session("n1", "2026-11-10", bench(80)),
                 session("n2", "2026-11-11", bench(80)), session("n3", "2026-11-12", bench(85)))


# --- baseline resets -----------------------------------------------------------------


async def test_unmarking_a_reset_judges_the_lift_again_without_it(phase, api, clock, model):
    await bench_week(phase, api, clock, model)
    before = bench_status(phase, "n3")
    clock.current = at("2026-11-12", 18)
    await said(phase, model, "I changed my grip", ("mark_baseline_reset", {
        "exercise_id": "bench-press", "date": "2026-11-12", "reason": "technique_change"}))
    assert bench_status(phase, "n3") == ("new_baseline", "baseline_reset")

    [undone] = await said(phase, model, "don't reset bench after all",
                          ("unmark_baseline_reset", {"exercise_id": "bench-press"}))

    assert not undone.is_error
    assert undone.content["removed"] == [{"from_date": "2026-11-12", "reason": "technique_change"}]
    assert bench_status(phase, "n3") == before == ("improved", None)


async def test_unmarking_picks_the_reset_of_the_given_day_and_refuses_when_there_is_none(phase, api, clock, model):
    await bench_week(phase, api, clock, model)
    clock.current = at("2026-11-12", 18)
    await said(phase, model, "two resets",
               ("mark_baseline_reset", {"exercise_id": "bench-press", "date": "2026-11-11", "reason": "rom_change"}),
               ("mark_baseline_reset", {"exercise_id": "bench-press", "date": "2026-11-12", "reason": "other"}))

    first, missing = await said(
        phase, model, "the one on the 11th wasn't a reset",
        ("unmark_baseline_reset", {"exercise_id": "bench-press", "from_date": "2026-11-11"}),
        ("unmark_baseline_reset", {"exercise_id": "bench-press", "from_date": "2026-11-05"}))

    assert first.content["removed"] == [{"from_date": "2026-11-11", "reason": "rom_change"}]
    assert missing.is_error and "2026-11-12" in missing.content["error"]  # names the resets there are
    assert bench_status(phase, "n2") != ("new_baseline", "baseline_reset")
    assert bench_status(phase, "n3") == ("new_baseline", "baseline_reset")


async def test_a_reset_marked_twice_on_one_day_is_stored_once(phase, api, clock, model):
    await bench_week(phase, api, clock, model)
    clock.current = at("2026-11-12", 18)
    args = {"exercise_id": "bench-press", "date": "2026-11-11", "reason": "rom_change"}
    await said(phase, model, "reset bench", ("mark_baseline_reset", args), ("mark_baseline_reset", args))
    await phase.command("lift/reset", {"exercise_id": "bench-press", "reason": "rom_change", "date": "2026-11-11"})

    assert phase.view("lift", {"exercise_id": "bench-press"})["resets"] == [
        {"from_date": "2026-11-11", "reason": "rom_change", "session_date": "2026-11-11"}]


async def test_not_a_reset_also_removes_a_reset_recorded_earlier_for_that_session(phase, api, clock, model, outbox):
    card = await reset_question(phase, api, clock, model, outbox)  # bench 65 x 5 on 12 Nov, 18.8 % down
    # before the tap, a note about that day made the coach mark a reset
    await said(phase, model, "I paused at the chest today",
               ("mark_baseline_reset", {"exercise_id": "bench-press", "date": "2026-11-12", "reason": "other"}))
    assert bench_status(phase, "n3") == ("new_baseline", "baseline_reset")

    await phase.on_button("not_a_reset", card.buttons[0][1].ref_id)

    assert bench_status(phase, "n3") == ("declined", None)
    assert phase.view("lift", {"exercise_id": "bench-press"})["resets"] == []


async def test_not_a_reset_keeps_a_reset_that_started_an_earlier_session(phase, api, clock, model, outbox):
    await said(phase, model, "new bench setup from the 10th",
               ("mark_baseline_reset", {"exercise_id": "bench-press", "date": "2026-11-10", "reason": "other"}))
    model.script(reply_json(message(send=False)))  # the 10th's session now starts a baseline: feedback too
    card = await reset_question(phase, api, clock, model, outbox)

    await phase.on_button("not_a_reset", card.buttons[0][1].ref_id)

    assert bench_status(phase, "n1") == ("new_baseline", "baseline_reset")
    assert [r["from_date"] for r in phase.view("lift", {"exercise_id": "bench-press"})["resets"]] == ["2026-11-10"]


async def test_the_web_unmarks_a_reset_like_chat(phase, api, clock, model):
    await bench_week(phase, api, clock, model)
    await phase.command("lift/reset", {"exercise_id": "bench-press", "reason": "rom_change", "date": "2026-11-12"})

    result = await phase.command("lift/unreset", {"exercise_id": "bench-press", "from_date": "2026-11-12"})

    assert result["removed"] == [{"from_date": "2026-11-12", "reason": "rom_change"}]
    assert phase.view("lift", {"exercise_id": "bench-press"})["resets"] == []


# --- extra sessions ----------------------------------------------------------------


async def test_an_extra_session_is_deleted_by_saying_so(phase, clock, model):
    clock.current = at("2026-11-11", 18)
    [added] = await said(phase, model, "I played football for an hour, 600 kcal", ("set_session_status", {
        "date": "2026-11-11", "status": "extra", "type": "other", "name": "Football", "kcal": 600}))
    [extra] = added.content["extras"]

    [cleared] = await said(phase, model, "delete the football, that was last week",
                           ("set_session_status", {"date": "2026-11-11", "status": "clear",
                                                   "extra_id": extra["extra_id"]}))

    assert not cleared.is_error and cleared.content["extras"] == []
    assert phases.daily_target(phase, D(2026, 11, 11))["kcal"] == phases.daily_target(phase, D(2026, 11, 10))["kcal"]


# --- setup changes -----------------------------------------------------------------


async def test_a_setup_change_goes_back_to_the_value_before(phase, clock, model):
    clock.current = at("2026-11-16", 20)
    await said(phase, model, "remind me at 21:15",
               ("record_setup_value", {"key": "logistics.evening_reminder_time", "value": "21:15"}),
               ("record_setup_value", {"key": "logistics.evening_reminder_time", "value": "21:45"}))

    first, second, nothing = await said(
        phase, model, "keep the old reminder time",
        ("revert_setup_value", {"key": "logistics.evening_reminder_time"}),
        ("revert_setup_value", {"key": "logistics.evening_reminder_time"}),
        ("revert_setup_value", {"key": "logistics.evening_reminder_time"}))

    assert (first.content["reverted"], first.content["back_to"]) == ("21:45", "21:15")
    assert (second.content["reverted"], second.content["back_to"]) == ("21:15", "20:30")
    assert nothing.is_error and "phase start" in nothing.content["error"]
    assert phases.setup_value(phase, "logistics.evening_reminder_time") == "20:30"
    assert phases.params_on(phase, D(2026, 11, 16))["messaging"]["evening_reminder_time"] == "20:30"


async def test_reverting_a_change_that_came_with_new_targets_never_moves_them_without_a_tap(phase, clock, model):
    result = await request(phase, clock, model, type="calibration_change", new_values={"lifting_kcal_per_session": 200})
    await phase.on_button("approve_proposal", result["id"], at("2026-12-08", 13))
    targets = phase.db.value("SELECT COUNT(*) FROM targets")

    await said(phase, model, "lifting was 300 after all", ("revert_setup_value", {"key": "lifting_kcal_per_session"}))

    # recorded back like any target-moving change (a card for the tap), never deleted with its targets
    assert phases.params(phase)["activity"]["lifting_kcal_per_session"] == 200
    assert phase.db.value("SELECT COUNT(*) FROM targets") == targets


async def test_the_web_reverts_a_setup_change_like_chat(phase, clock, model):
    clock.current = at("2026-11-16", 20)
    await said(phase, model, "no progress photos",
               ("record_setup_value", {"key": "photos_enabled", "value": False}))

    result = await phase.command("setup/revert", {"key": "photos_enabled"})

    assert (result["reverted"], result["back_to"]) == (False, True)
    assert phases.params(phase)["measurements"]["photos_enabled"] is True


async def test_reverting_an_earlier_change_goes_back_from_today_and_keeps_the_days_it_covered(phase, clock, model):
    clock.current = at("2026-11-16", 20)
    await said(phase, model, "remind me at 21:15",
               ("record_setup_value", {"key": "logistics.evening_reminder_time", "value": "21:15"}))
    clock.current = at("2026-11-18", 9)

    [undone] = await said(phase, model, "keep the old reminder time",
                          ("revert_setup_value", {"key": "logistics.evening_reminder_time"}))

    assert (undone.content["reverted"], undone.content["back_to"]) == ("21:15", "20:30")
    assert phases.setup_value(phase, "logistics.evening_reminder_time") == "20:30"
    evening = {day: phases.params_on(phase, D(2026, 11, day))["messaging"]["evening_reminder_time"]
               for day in (15, 16, 17, 18)}
    assert evening == {15: "20:30", 16: "21:15", 17: "21:15", 18: "20:30"}


async def test_reverting_an_earlier_change_with_no_value_before_goes_back_to_the_default_from_today(
        phase, clock, model):
    clock.current = at("2026-11-16", 20)
    await said(phase, model, "6-week blocks", ("record_setup_value", {"key": "block_weeks", "value": 6}))
    clock.current = at("2026-11-18", 9)

    [undone] = await said(phase, model, "5 weeks after all", ("revert_setup_value", {"key": "block_weeks"}))

    assert not undone.is_error and undone.content["back_to"] == 5  # the phase's default
    assert phases.params_on(phase, D(2026, 11, 17))["reviews"]["block_weeks"] == 6
    assert phases.params_on(phase, D(2026, 11, 18))["reviews"]["block_weeks"] == 5
