"""Any recorded value can change mid-phase (coach-control ticket 02).

`record_setup_value` during a phase: a value that moves targets (start
values, calibration, cut level or goal, fat g/kg) becomes a setup-change card
with old -> new targets and the MFP goal; one tap applies the setup change, a
targets row from today and the MFP goal write, once. Values that don't move
targets (logistics, photos, time goal, the step goal) apply directly.

Worked example, the moderate cut of test_cut (`cut_phase`, started Mon 9 Nov):
maintenance 2536 kcal (no counted activity), deficit 750, so 1786 a day and
the MFP goal 1786. From week 2 macros use week 1's trend, 79.5 kg: protein
2.5 x 79.5 = 199 g, fat 0.6 x 79.5 = 48 g.
- Maintenance 2400: 2400 - 750 = 1650 a day; carbs (1650 - 795 - 429.3) / 4 = 106 g.
- Conservative (500): 2536 - 500 = 2036 a day, +250 (over the ±200 the coach
  keeps to: advice); target rate -500 x 7 / 7500 = -0.47 kg/week, band
  -0.47 x (1 ± 0.4) = -0.65 to -0.28; carbs (2036 - 795 - 429.3) / 4 = 203 g.
"""

import datetime

from fa_coach import phases, proposals
from fakes import reply, tool_call
from test_cut import cut_phase  # noqa: F401
from test_phase_start import diet_history  # noqa: F401
from test_weekly_checkin import at, phase  # noqa: F401

Date = datetime.date
WED = at("2026-11-18", 12)


async def record(coach, model, clock, key: str, value, now: datetime.datetime = WED):
    """The user gives a new value; the chat model records it. The tool result."""
    clock.current = now
    start = len(model.requests)
    model.script(tool_call("record_setup_value", key=key, value=value), reply("OK."))
    await coach.on_message(f"{key} is {value}")
    return model.results(start)[0]


def card_of(outbox, proposal_id: str):
    return [m for m in outbox.sent if m.ref == f"proposal:{proposal_id}"][-1]


def state(coach) -> tuple:
    """Everything a tap may change: targets rows, setup history, the setup."""
    return (coach.db.value("SELECT COUNT(*) FROM targets"), coach.db.value("SELECT COUNT(*) FROM setup_changes"),
            phases.active(coach)["setup"])


async def test_a_maintenance_change_sends_a_card_and_the_tap_applies_targets_and_one_mfp_write(
        cut_phase, api, clock, model, outbox):
    before, writes = state(cut_phase), len(api.goal_writes())

    result = await record(cut_phase, model, clock, "maintenance_estimate_kcal", 2400)

    assert not result.is_error, result.content
    proposal = result.content["proposal"]
    assert proposal["type"] == "setup_change" and proposal["status"] == "open"
    assert proposal["new_values"] == {"maintenance_estimate_kcal": 2400}
    card = card_of(outbox, proposal["id"])
    assert "Maintenance estimate: 2,536 → 2,400 kcal" in card.text
    assert "Average daily target: 1,786 → 1,650 kcal" in card.text
    assert "MyFitnessPal goal: 1,786 → 1,650 kcal" in card.text
    assert "Nothing changes until you tap Approve" in card.text
    assert [b.action for b in card.buttons[0]] == ["approve_proposal", "reject_proposal"]
    # nothing changes before the tap
    assert state(cut_phase) == before and len(api.goal_writes()) == writes
    assert phases.targets(cut_phase, WED.date())["avg_daily_target_kcal"] == 1786

    await cut_phase.on_button("approve_proposal", proposal["id"], at("2026-11-18", 13))
    await cut_phase.on_button("approve_proposal", proposal["id"], at("2026-11-18", 13, 1))

    targets = phases.targets(cut_phase, WED.date())
    assert (round(targets["avg_daily_target_kcal"]), round(targets["base_maintenance_kcal"]),
            round(targets["surplus_kcal"]), targets["maintenance_estimate_kcal"]) == (1650, 2400, -750, 2400)
    assert phases.targets(cut_phase, Date(2026, 11, 17))["avg_daily_target_kcal"] == 1786  # from today on
    assert api.goal_writes()[writes:] == [{"kcal": 1650, "protein_g": 199, "carbs_g": 106, "fat_g": 48}]
    assert phases.setup_value(cut_phase, "maintenance_estimate_kcal") == 2400
    assert phases.setup_on(cut_phase, phases.active(cut_phase), Date(2026, 11, 17))["maintenance_estimate_kcal"] == 2536
    row = cut_phase.db.one("SELECT source, ref, valid_from FROM setup_changes WHERE key = 'maintenance_estimate_kcal'"
                           " ORDER BY id DESC LIMIT 1")
    assert (row["ref"], row["valid_from"]) == (proposal["id"], "2026-11-18")
    edited = [e for e in outbox.edits if e.ref == f"proposal:{proposal['id']}"][-1].text
    assert "Approved" in edited and "1,650 kcal" in edited


async def test_a_cut_level_change_recomputes_the_deficit_and_the_band(cut_phase, api, clock, model, outbox):
    result = await record(cut_phase, model, clock, "cut_level", "conservative")

    proposal = result.content["proposal"]
    assert proposal["new_values"] == {"cut_level": "conservative", "deficit_kcal": 500}
    card = card_of(outbox, proposal["id"])
    assert "Cut: conservative, 500 kcal a day below maintenance" in card.text
    assert "target rate -0.47 kg/week (band -0.65 to -0.28)" in card.text
    assert "Average daily target: 1,786 → 2,036 kcal" in card.text
    assert "exceeds_max_change" in [a["violation"] for a in proposal["advice"]]  # +250: advice, never a block
    assert "The coach advises against it" in card.text
    assert phases.params(cut_phase)["weight_band_kg_per_week"][0]["low"] == -0.98

    await cut_phase.on_button("approve_proposal", proposal["id"], at("2026-11-18", 13))

    assert round(phases.targets(cut_phase, WED.date())["surplus_kcal"]) == -500
    assert phases.params(cut_phase)["weight_band_kg_per_week"] == [
        {"from_week": 1, "to_week": None, "low": -0.65, "high": -0.28}]
    assert phases.params_on(cut_phase, Date(2026, 11, 17))["weight_band_kg_per_week"][0]["low"] == -0.98
    assert api.goal_writes()[-1] == {"kcal": 2036, "protein_g": 199, "carbs_g": 203, "fat_g": 48}


async def test_a_logistics_change_applies_directly_without_a_card(cut_phase, clock, model, outbox):
    targets = cut_phase.db.value("SELECT COUNT(*) FROM targets")

    result = await record(cut_phase, model, clock, "logistics.evening_reminder_time", "21:15")

    assert not result.is_error and result.content["updated"] == {"logistics.evening_reminder_time": "21:15"}
    assert phases.params(cut_phase)["messaging"]["evening_reminder_time"] == "21:15"
    assert proposals.open_proposals(cut_phase) == [] and not [m for m in outbox.sent if m.buttons]
    assert cut_phase.db.value("SELECT COUNT(*) FROM targets") == targets


async def test_a_change_with_no_room_for_carbs_offers_options_instead_of_a_card(cut_phase, clock, model, outbox):
    """Maintenance 1800: 1800 - 750 = 1050 a day, below protein + fat (1224 kcal)."""
    before = state(cut_phase)

    result = await record(cut_phase, model, clock, "maintenance_estimate_kcal", 1800)

    assert not result.is_error, result.content
    assert result.content["applied"] is False and "carbs would be below 0" in result.content["problem"]
    assert "smaller_deficit" in [o["option"] for o in result.content["options"]]
    assert not [m for m in outbox.sent if m.buttons] and state(cut_phase) == before


async def test_undoing_an_applied_setup_change_proposes_it_back(cut_phase, clock, model, outbox):
    first = (await record(cut_phase, model, clock, "maintenance_estimate_kcal", 2400)).content["proposal"]
    await cut_phase.on_button("approve_proposal", first["id"], at("2026-11-18", 13))
    before = state(cut_phase)

    clock.current = at("2026-11-18", 14)
    start = len(model.requests)
    model.script(tool_call("revert_setup_value", key="maintenance_estimate_kcal"), reply("Card sent."))
    await cut_phase.on_message("keep the old maintenance")
    back = model.results(start)[0].content

    assert back["proposal"]["new_values"] == {"maintenance_estimate_kcal": 2536}
    assert "Maintenance estimate: 2,400 → 2,536 kcal" in card_of(outbox, back["proposal"]["id"]).text
    assert state(cut_phase) == before  # nothing until the tap


async def test_a_reverse_maintenance_change_moves_base_and_surplus_but_not_what_you_eat(phase, api, clock, model, outbox):
    """The reverse eats starting calories + its increases: 2300 a day stays,
    base 2536 -> 2400 and the surplus -236 -> -100, so the MFP goal (base +
    surplus, 2300) stays and nothing is written."""
    writes = len(api.goal_writes())

    result = await record(phase, model, clock, "maintenance_estimate_kcal", 2400, at("2026-11-16", 12))
    proposal = result.content["proposal"]
    await phase.on_button("approve_proposal", proposal["id"], at("2026-11-16", 13))

    targets = phases.targets(phase, Date(2026, 11, 16))
    assert (round(targets["avg_daily_target_kcal"]), round(targets["base_maintenance_kcal"]),
            round(targets["surplus_kcal"])) == (2300, 2400, -100)
    assert len(api.goal_writes()) == writes


# --- code-review fixes ------------------------------------------------------------------


async def test_without_targets_a_value_that_can_move_them_is_refused_and_nothing_is_recorded(
        cut_phase, clock, model, outbox):
    """Fail closed (CLAUDE.md: targets change only after the tap): with no
    targets row to compute from, a target-moving value never applies."""
    cut_phase.db.execute("DELETE FROM targets")
    before = state(cut_phase)

    for key, value in (("maintenance_estimate_kcal", 2400), ("cut_level", "conservative"),
                       ("run_kcal_discount", 0.5), ("fat_g_per_kg_start", 0.7)):
        result = await record(cut_phase, model, clock, key, value)
        assert result.is_error and "targets" in result.content["error"], (key, result.content)

    assert state(cut_phase) == before and not [m for m in outbox.sent if m.buttons]
    other = await record(cut_phase, model, clock, "block_weeks", 6)  # moves no targets: still applies
    assert other.content["updated"] == {"block_weeks": 6}


async def test_a_goal_set_mid_cut_drives_the_deficit_and_a_level_set_later_decides_again(
        cut_phase, api, clock, model, outbox):
    """Wed 18 Nov, trend 79.5 kg: 75 kg by 13 Jan (8 weeks) needs 4.5 x 7500 /
    56 = 603 -> 600 kcal a day; the moderate level (750) is cleared, so 2536 -
    600 = 1936 a day, target rate -0.56 kg/week, band -0.78 to -0.34. Then
    conservative: the level decides again, 500 (2036 a day)."""
    goal = {"weight_kg": 75, "date": "2027-01-13"}
    result = await record(cut_phase, model, clock, "goal", goal)

    proposal = result.content["proposal"]
    assert proposal["new_values"] == {"goal": goal, "cut_level": None, "deficit_kcal": 600}
    card = card_of(outbox, proposal["id"])
    assert "Cut level: moderate → none" in card.text
    assert "Average daily target: 1,786 → 1,936 kcal" in card.text
    await cut_phase.on_button("approve_proposal", proposal["id"], at("2026-11-18", 13))
    assert phases.setup_value(cut_phase, "cut_level") is None
    assert round(phases.targets(cut_phase, WED.date())["surplus_kcal"]) == -600
    assert phases.params(cut_phase)["weight_band_kg_per_week"][0]["low"] == -0.78

    level = await record(cut_phase, model, clock, "cut_level", "conservative", at("2026-11-18", 14))

    assert level.content["proposal"]["new_values"] == {"cut_level": "conservative", "deficit_kcal": 500}
    await cut_phase.on_button("approve_proposal", level.content["proposal"]["id"], at("2026-11-18", 15))
    assert round(phases.targets(cut_phase, WED.date())["surplus_kcal"]) == -500
    assert phases.setup_value(cut_phase, "goal") == goal
