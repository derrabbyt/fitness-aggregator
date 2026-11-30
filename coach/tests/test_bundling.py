"""No daily message cap; non-urgent messages are bundled (coach-control ticket 06).

Non-urgent senders (evening recap and missing-log reminder, training
feedback, new exercise, measurement reminders) add to the day's bundle, sent
as one message at the evening reminder time (20:30 in the setup). Urgent
ones go out right away: day questions, reset questions, proposals, phase
cards, the weekly check-in, reviews.

The reverse from test_weekly_checkin starts Mon 9 Nov 2026 with a bench
history of 80 x 5 on 10 Oct.
"""

import datetime

from fa_coach import messaging, phases
from fakes import food, reply, reply_json, session, tool_call
from test_training_feedback import at, bench, lifted, message
from test_weekly_checkin import phase  # noqa: F401


def evening(day: str) -> datetime.datetime:
    return at(day, 20) + datetime.timedelta(minutes=30)


async def test_non_urgent_items_wait_for_the_evening_and_go_out_as_one_message(phase, api, clock, model, outbox):
    model.script(reply_json(message("PR: bench 82.5 × 5.")))

    # n1 is the first session after a break; n2 beats 80 x 5 (a PR). At noon the
    # baseline photo set (due on the start date) is also still open: overdue, so
    # its reminder goes out right away.
    await lifted(phase, api, clock, "2026-11-12", session("n1", "2026-11-10", bench(80)),
                 session("n2", "2026-11-12", bench(82.5)))
    clock.current = at("2026-11-12", 18)
    await phase.run_due_jobs()
    [photos] = outbox.sent  # the PR is held for the evening
    assert photos.text.startswith("📏 Check-in day.")
    outbox.clear()

    clock.current = evening("2026-11-12")  # nothing logged today: the missing-log reminder joins
    await phase.run_due_jobs()

    [bundle] = outbox.sent
    assert bundle.buttons == ()
    assert bundle.text == ("PR: bench 82.5 × 5.\n\n"
                           "Evening check: today's food, weight and steps are not in MyFitnessPal yet.")

    clock.current = at("2026-11-12", 22)
    await phase.run_due_jobs()
    assert len(outbox.sent) == 1  # once


async def test_an_item_after_the_days_bundle_waits_for_the_next_evening(phase, api, clock, model, outbox):
    clock.current = evening("2026-11-12")
    await phase.run_due_jobs()  # the overdue photo reminder (right away), the missing-log reminder (the bundle)
    assert len(outbox.sent) == 2
    outbox.clear()

    model.script(reply_json(message("PR: bench 82.5 × 5.")))
    api.sessions += [session("n1", "2026-11-10", bench(80)), session("n2", "2026-11-12", bench(82.5))]
    clock.current = at("2026-11-12", 22)  # a late session
    await phase.sync()
    await phase.run_due_jobs()
    assert outbox.sent == []

    clock.current = evening("2026-11-13")
    await phase.run_due_jobs()
    [bundle] = outbox.sent
    assert bundle.text.startswith("PR: bench 82.5 × 5.\n\nEvening check:")


async def test_without_an_evening_time_an_item_goes_out_right_away(phase, api, clock, model, outbox):
    model.script(tool_call("record_setup_value", key="logistics.evening_reminder_time", value=None),
                 reply("No evening reminder from now on."))
    await phase.on_message("no evening reminders please", at("2026-11-12", 8))
    outbox.clear()
    model.script(reply_json(message("PR: bench 82.5 × 5.")))

    await lifted(phase, api, clock, "2026-11-12", session("n1", "2026-11-10", bench(80)),
                 session("n2", "2026-11-12", bench(82.5)))

    assert outbox.texts[0] == "PR: bench 82.5 × 5."  # then the photo reminder, on its own


# --- urgent: right away ----------------------------------------------------------------


async def test_a_reset_question_goes_out_right_away(phase, api, clock, model, outbox):
    model.script(reply_json(message(send=False)), reply_json(message("Lighter bench today.")))
    await lifted(phase, api, clock, "2026-11-11", session("n1", "2026-11-10", bench(80)),
                 session("n2", "2026-11-11", bench(80)))
    outbox.clear()

    await lifted(phase, api, clock, "2026-11-12", session("n3", "2026-11-12", bench(65)))  # 18.8 % down, at noon

    [card] = outbox.sent
    assert card.text.startswith("Lighter bench today.\n\nBench Press: 18.8 % below") and card.buttons


def logged(api, day: str, kcal: float) -> None:
    api.days[day] = {"food": food(kcal), "weight_kg": 80.6, "steps": 9000}


async def test_a_day_question_found_by_a_sync_goes_out_right_away_while_the_bundle_waits(
        phase, api, clock, model, outbox):
    for day, kcal in (("2026-11-09", 2300), ("2026-11-10", 2300), ("2026-11-11", 158)):
        logged(api, day, kcal)
    model.script(reply_json(message("PR: bench 82.5 × 5.")))

    await lifted(phase, api, clock, "2026-11-12", session("n1", "2026-11-10", bench(80)),
                 session("n2", "2026-11-12", bench(82.5)))

    [question] = day_questions(outbox)  # (the overdue photo reminder went out too)
    assert question.text.startswith("Yesterday: 158 kcal") and question.buttons
    assert not [m for m in outbox.sent if m.text.startswith("PR:")]  # the PR waits for the evening


def day_questions(outbox) -> list:
    return [m for m in outbox.sent if (m.ref or "").startswith("day-question:")]


async def test_a_day_question_a_night_sync_finds_waits_until_eight(phase, api, clock, model, outbox):
    """Quiet hours (22:00-08:00) for what the coach finds on its own; a card
    answering the user is never held."""
    for day, kcal in (("2026-11-09", 2300), ("2026-11-10", 2300), ("2026-11-11", 158)):
        logged(api, day, kcal)
    clock.current = at("2026-11-12", 23)

    await phase.sync()
    await phase.run_due_jobs(at("2026-11-13", 7))
    assert day_questions(outbox) == []

    await phase.run_due_jobs(at("2026-11-13", 8))
    [question] = day_questions(outbox)
    assert question.text.startswith("Wed 11 Nov: 158 kcal") and question.buttons
    await phase.run_due_jobs(at("2026-11-13", 9))
    assert len(day_questions(outbox)) == 1


async def test_a_card_answering_the_user_at_night_goes_out_right_away(phase, clock, model, outbox):
    clock.current = at("2026-11-16", 23)
    model.script(tool_call("record_setup_value", key="maintenance_estimate_kcal", value=2400), reply("Card sent."))

    await phase.on_message("my maintenance is 2400")

    assert [m for m in outbox.sent if m.buttons] and outbox.texts[-1] == "Card sent."


async def test_the_evening_day_question_goes_out_however_many_messages_went_before(phase, api, clock, model, outbox):
    """The cut's lost "is that all you ate?": the daily cap held it back and it was never asked."""
    for day in ("2026-11-10", "2026-11-11", "2026-11-12"):
        logged(api, day, 2300)
    logged(api, "2026-11-13", 158)
    for hour in (8, 9, 10, 11):
        messaging.send(phase, f"Message at {hour}.", at("2026-11-13", hour), kind="test")
    outbox.clear()

    clock.current = evening("2026-11-13")
    await phase.run_due_jobs()

    questions = [m for m in outbox.sent if (m.ref or "").startswith("day-question:")]
    assert len(questions) == 1 and questions[0].text.startswith("Today: 158 kcal")
    assert all(r.task_skills != ("evening-recap",) for r in model.requests)  # no recap on a day in question


# --- the old limit setting ---------------------------------------------------------------


async def test_the_message_limit_is_no_setup_value_any_more(phase, model):
    assert "max_unprompted_messages_per_day" not in phases.params(phase)["messaging"]
    start = len(model.requests)
    model.script(tool_call("record_setup_value", key="logistics.max_unprompted_messages_per_day", value=2),
                 reply("There's no message limit."))

    await phase.on_message("at most 2 messages a day")

    assert model.results(start)[0].is_error


async def test_a_phase_stored_with_the_old_limit_still_takes_changes(phase, model):
    phase.db.execute("UPDATE phases SET setup = json_set(setup, '$.logistics.max_unprompted_messages_per_day', 2)")
    start = len(model.requests)
    model.script(tool_call("record_setup_value", key="logistics.evening_reminder_time", value="21:00"),
                 reply("Evening reminder at 21:00 from today."))

    await phase.on_message("evening reminder at 9pm please")

    [result] = model.results(start)
    assert not result.is_error, result.content
    assert phases.params(phase)["messaging"]["evening_reminder_time"] == "21:00"
