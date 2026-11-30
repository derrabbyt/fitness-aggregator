"""The web follows chat's rules (coach-control ticket 09): Setup edits run
`record_setup_value` as chat does, so a value that moves targets answers
"sent to Telegram for your tap" (its card, nothing changed) and the rest
apply directly; each value the page lists with a change since the phase
start offers an undo (`setup/revert`, chat's `revert_setup_value`).

Phase & targets lists the phase's recorded values (part `values`). The
reverse of test_weekly_checkin starts Mon 9 Nov 2026: maintenance 2536,
starting calories 2000 + 300 in week 1 (2300 a day), starting trend weight
80.5 kg, fat 0.9 g/kg, photos on, no time goal. The cut of test_cut:
moderate, 750 kcal below maintenance 2536 (1786 a day).
"""

import pytest

from fa_coach import phases, proposals, views
from fakes import reply, tool_call
from test_cut import cut_phase  # noqa: F401
from test_weekly_checkin import at, phase  # noqa: F401

TUE = at("2026-11-10", 12)


def view(coach, name: str) -> dict:
    data = coach.view(name)
    assert views.errors(coach, name, data) == []
    return data


def values(coach) -> dict:
    return {v["key"]: v for v in view(coach, "setup/phase-targets")["values"]["items"]}


def cards(outbox) -> list:
    return [m for m in outbox.sent if m.buttons]


async def refused(coach, name: str, body: dict) -> tuple[int, str]:
    with pytest.raises(views.WebError) as err:
        await coach.command(name, body)
    return err.value.status, err.value.message


# --- the values Phase & targets lists ---------------------------------------------------------


async def test_phase_and_targets_list_the_phase_values_as_recorded_with_nothing_to_undo(phase):
    v = values(phase)

    assert list(v) == ["maintenance_estimate_kcal", "maintenance_includes_activity", "starting_calories_kcal",
                       "week1_increase_kcal", "starting_trend_weight_kg", "fat_g_per_kg_start", "time_goal_weeks",
                       "block_weeks", "photos_enabled"]
    assert {k: x["text"] for k, x in v.items()} == {
        "maintenance_estimate_kcal": "2,536 kcal", "maintenance_includes_activity": "yes",
        "starting_calories_kcal": "2,000 kcal", "week1_increase_kcal": "300 kcal",
        "starting_trend_weight_kg": "80.5 kg", "fat_g_per_kg_start": "0.9 g/kg", "time_goal_weeks": "none",
        "block_weeks": "5 weeks", "photos_enabled": "yes"}
    assert v["maintenance_estimate_kcal"] | {"undo": None} == {
        "key": "maintenance_estimate_kcal", "label": "Maintenance estimate", "kind": "number", "value": 2536,
        "text": "2,536 kcal", "unit": "kcal", "min": 0, "step": 10, "moves_targets": True,
        "editable": True,
        "undo": None}
    assert (v["photos_enabled"]["kind"], v["photos_enabled"]["moves_targets"]) == ("boolean", False)
    assert all(x["undo"] is None for x in v.values())
    assert view(phase, "setup/phase-targets")["values"]["pending"] == []


async def test_a_cut_lists_its_level_goal_and_end_date(cut_phase):
    v = values(cut_phase)

    assert (v["cut_level"]["kind"], v["cut_level"]["value"], v["cut_level"]["options"]) == (
        "choice", "moderate", ["conservative", "moderate", "aggressive"])
    assert (v["end_date"]["kind"], v["end_date"]["text"]) == ("date", "none")
    assert "week1_increase_kcal" not in v


async def test_without_a_phase_no_values_are_listed(coach):
    assert view(coach, "setup/phase-targets")["values"] == {"editable": False, "items": [], "pending": []}


# --- a change: same tool as chat -------------------------------------------------------------


async def test_a_target_moving_value_is_sent_to_telegram_and_changes_nothing_until_the_tap(
        cut_phase, api, clock, outbox):
    clock.current = at("2026-11-18", 12)
    targets, writes = phases.targets(cut_phase), len(api.goal_writes())

    result = await cut_phase.command("setup/phase-value", {"key": "maintenance_estimate_kcal", "value": 2400})

    assert result["outcome"]["status"] == "sent"
    assert result["outcome"]["message"].startswith("Sent to Telegram for your tap.")
    assert views.errors(cut_phase, "setup/phase-targets", result["section"]) == []
    [card] = cards(outbox)
    assert card.text.startswith("Setup change, from the day you approve it:")
    assert "Maintenance estimate: 2,536 → 2,400 kcal" in card.text
    assert phases.targets(cut_phase) == targets and len(api.goal_writes()) == writes
    assert values(cut_phase)["maintenance_estimate_kcal"]["value"] == 2536
    [pending] = result["section"]["values"]["pending"]
    assert (pending["id"], pending["change"]) == (result["outcome"]["proposal_id"], "maintenance estimate → 2,400 kcal")

    again = await cut_phase.command("setup/phase-value", {"key": "maintenance_estimate_kcal", "value": 2400})
    assert again["outcome"]["status"] == "waiting" and len(cards(outbox)) == 1

    await cut_phase.on_button("approve_proposal", pending["id"], at("2026-11-18", 13))

    v = values(cut_phase)["maintenance_estimate_kcal"]
    assert v["value"] == 2400
    assert v["undo"] == {"valid_from": "2026-11-18", "back_to": 2536, "back_to_text": "2,536 kcal", "needs_tap": True}
    assert api.goal_writes()[writes:] == [{"kcal": 1650, "protein_g": 199, "carbs_g": 106, "fat_g": 48}]


async def test_a_value_that_moves_no_targets_applies_directly_and_can_be_undone(phase, clock, outbox):
    clock.current = TUE
    targets = phases.targets(phase)

    result = await phase.command("setup/phase-value", {"key": "block_weeks", "value": 6})

    assert result["outcome"] == {"status": "applied", "message": "Saved. Applies from today."}
    v = values(phase)["block_weeks"]
    assert (v["value"], v["text"]) == (6, "6 weeks")
    assert v["undo"] == {"valid_from": "2026-11-10", "back_to": 5, "back_to_text": "5 weeks (default)",
                         "needs_tap": False}
    assert cards(outbox) == [] and phases.targets(phase) == targets

    undone = await phase.command("setup/revert", {"key": "block_weeks"})

    assert undone["outcome"] == {"status": "applied", "message": "Undone. Back to 5 weeks (default)."}
    assert (values(phase)["block_weeks"]["value"], values(phase)["block_weeks"]["undo"]) == (5, None)


async def test_undoing_a_change_that_came_with_new_targets_is_sent_to_telegram(cut_phase, clock, outbox):
    clock.current = at("2026-11-18", 12)
    sent = await cut_phase.command("setup/phase-value", {"key": "cut_level", "value": "conservative"})
    await cut_phase.on_button("approve_proposal", sent["outcome"]["proposal_id"], at("2026-11-18", 13))
    targets = phases.targets(cut_phase)

    undone = await cut_phase.command("setup/revert", {"key": "cut_level"})

    assert undone["outcome"]["status"] == "sent"
    assert "Cut level: conservative → moderate" in cards(outbox)[-1].text
    assert phases.targets(cut_phase) == targets and values(cut_phase)["cut_level"]["value"] == "conservative"


async def test_a_goal_the_cut_had_no_value_for_reverts_to_the_default_through_a_card(cut_phase, clock, outbox):
    """The cut started with a level and no goal. A goal set mid-cut clears the
    level (it drives the deficit); its undo is offered and goes back to no
    goal with the level as it was, through a card: 75 kg by 13 Jan, 600 kcal
    (test_setup_change), back to moderate's 750."""
    clock.current = at("2026-11-18", 12)
    goal = {"weight_kg": 75, "date": "2027-01-13"}
    sent = await cut_phase.command("setup/phase-value", {"key": "goal", "value": goal})
    await cut_phase.on_button("approve_proposal", sent["outcome"]["proposal_id"], at("2026-11-18", 13))
    assert values(cut_phase)["goal"]["undo"] == {"valid_from": "2026-11-18", "back_to": None,
                                                 "back_to_text": "not set", "needs_tap": True}
    targets = phases.targets(cut_phase)

    undone = await cut_phase.command("setup/revert", {"key": "goal"})

    assert undone["outcome"]["status"] == "sent"
    proposal = proposals.get(cut_phase, undone["outcome"]["proposal_id"])
    assert proposal["new_values"] == {"goal": None, "cut_level": "moderate", "deficit_kcal": 750}
    assert phases.targets(cut_phase) == targets  # nothing until the tap
    await cut_phase.on_button("approve_proposal", proposal["id"], at("2026-11-18", 14))
    assert (phases.setup_value(cut_phase, "goal"), phases.setup_value(cut_phase, "cut_level")) == (None, "moderate")
    assert round(phases.targets(cut_phase)["surplus_kcal"]) == -750


async def test_the_web_edits_a_cuts_goal_through_the_same_tool(cut_phase, clock, outbox):
    clock.current = at("2026-11-18", 12)
    goal = values(cut_phase)["goal"]
    assert (goal["kind"], goal["editable"]) == ("goal", True)

    result = await cut_phase.command("setup/phase-value", {"key": "goal", "value": {"weight_kg": 75,
                                                                                   "date": "2027-01-13"}})

    assert result["outcome"]["status"] == "sent"
    assert "Goal: none → 75 kg by 2027-01-13" in cards(outbox)[-1].text
    bad = await refused(cut_phase, "setup/phase-value", {"key": "goal", "value": {"weight_kg": 75}})
    assert bad == (400, "goal: {'weight_kg': 75} is not valid under any of the given schemas")


async def test_no_room_for_carbs_is_refused_with_the_options_and_no_card(cut_phase, clock, outbox):
    clock.current = at("2026-11-18", 12)

    status, message = await refused(cut_phase, "setup/phase-value", {"key": "maintenance_estimate_kcal", "value": 1800})

    assert status == 400 and "carbs would be below 0" in message and "A deficit of at most" in message
    assert cards(outbox) == [] and proposals.open_proposals(cut_phase) == []


@pytest.mark.parametrize("body, reason", [
    ({"key": "goal", "value": {"weight_kg": 75, "date": "2027-01-31"}},
     "'goal' isn't a phase value here."),  # a cut's value
    ({"key": "logistics.evening_reminder_time", "value": "21:00"},
     "'logistics.evening_reminder_time' isn't a phase value here."),
    ({"key": "maintenance_estimate_kcal", "value": 0},  # the math needs a positive number; a range is advice
     "maintenance_estimate_kcal: 0 is less than or equal to the minimum of 0"),
    ({"key": "block_weeks"}, "value is missing."),
])
async def test_a_bad_phase_value_is_refused_with_its_reason(phase, outbox, body, reason):
    assert await refused(phase, "setup/phase-value", body) == (400, reason)
    assert cards(outbox) == []


async def test_while_a_phase_setup_is_open_no_phase_value_is_changed(phase, model):
    model.script(reply("Here is what I read. Confirm?"))
    await phase.on_message("start reverse")

    assert (await refused(phase, "setup/phase-value", {"key": "block_weeks", "value": 6}))[0] == 409
    assert all(not v["editable"] for v in values(phase).values())


# --- the other Setup pages offer undo too ----------------------------------------------------


async def test_a_step_goal_change_offers_its_undo(phase, clock):
    clock.current = TUE
    result = await phase.command("setup/step-goal", {"step_goal": 8000})

    assert views.errors(phase, "setup/phase-targets", result) == []
    assert result["step_goal"]["undo"] == {"valid_from": "2026-11-10", "back_to": 10000,
                                           "back_to_text": "10,000 steps (default)", "needs_tap": False}
    await phase.command("setup/revert", {"key": "step_goal"})
    assert view(phase, "setup/phase-targets")["step_goal"]["undo"] is None
    assert phases.params(phase)["steps"]["step_goal"] == 10000


async def test_a_messaging_change_offers_its_undo(phase, clock):
    clock.current = TUE
    result = await phase.command("setup/messaging", {"field": "evening_reminder_time", "value": "21:15"})

    assert views.errors(phase, "setup/messaging", result) == []
    assert result["undo"] == {"evening_reminder_time": {"valid_from": "2026-11-10", "back_to": "20:30",
                                                        "back_to_text": "20:30", "needs_tap": False}}
    await phase.command("setup/revert", {"key": "logistics.evening_reminder_time"})
    assert view(phase, "setup/messaging")["undo"] == {}
    assert view(phase, "setup/messaging")["evening_reminder_time"] == "20:30"


async def test_an_activity_change_goes_through_chats_tool_and_its_undo_through_telegram(phase, api, clock, outbox):
    clock.current = TUE
    result = await phase.command("setup/activity", {"values": {"lifting_kcal_per_session": 250}})

    assert result["outcome"]["status"] == "sent"
    [card] = cards(outbox)
    assert card.text.startswith("Setup change, from the day you approve it:")  # the card chat sends
    assert "Lifting kcal per session: 300 → 250 kcal" in card.text
    assert view(phase, "setup/activity")["values"]["lifting_kcal_per_session"]["value"] == 300

    await phase.on_button("approve_proposal", result["proposal"]["id"], at("2026-11-10", 13))

    a = view(phase, "setup/activity")
    assert a["values"]["lifting_kcal_per_session"]["value"] == 250
    assert a["undo"] == {"lifting_kcal_per_session": {"valid_from": "2026-11-10", "back_to": 300,
                                                      "back_to_text": "300 kcal", "needs_tap": True}}


async def test_an_activity_change_names_one_value_at_a_time(phase, outbox):
    assert await refused(phase, "setup/activity", {"values": {"lifting_kcal_per_session": 250,
                                                              "wrestling_kcal_per_session": 500}}) == (
        400, "Change one value at a time.")
    assert cards(outbox) == []


async def test_the_chat_and_the_web_record_a_value_the_same_way(phase, clock, model):
    """The same value from chat shows on the page with the same undo."""
    clock.current = TUE
    model.script(tool_call("record_setup_value", key="block_weeks", value=6), reply("OK."))
    await phase.on_message("make blocks 6 weeks")

    assert values(phase)["block_weeks"]["undo"]["back_to_text"] == "5 weeks (default)"
    assert values(phase)["block_weeks"]["value"] == 6
