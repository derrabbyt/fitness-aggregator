"""The daily target maths and the versioned targets / phases.

Worked example: base 2,400 kcal at 10,000 steps, P 2.0 / F 0.8 g/kg,
lifting 250 kcal, 0.03 kcal/step at 70 kg. Trend weight 80 kg, so
k = 0.03 x 80 / 70 = 0.0343 kcal/step; macros P 160 g, F 64 g and carbs
the rest: a rest day at the goal is (2400 - 640 - 576) / 4 = 296 g."""

import datetime
import json

import pytest

from fa_coach2 import targets
from tests2.fakes import TZ

DAY = "2026-12-07"
NOW = datetime.datetime(2026, 12, 7, 9, 0, tzinfo=TZ)
BASE = {"base_kcal": 2400, "protein_g_per_kg": 2.0, "fat_g_per_kg": 0.8}


def insert_targets(db, valid_from: str, **values) -> None:
    values = {**BASE, **values}
    db.execute(f"INSERT INTO targets (valid_from, {', '.join(values)}, created_at) "
               f"VALUES (?, {', '.join('?' * len(values))}, 't')", (valid_from, *values.values()))


def weigh(db, date: str, kg: float, outlier: int = 0) -> None:
    db.execute("INSERT INTO weigh_ins (date, weight_kg, outlier, synced_at) VALUES (?, ?, ?, 't')",
               (date, kg, outlier))


def steps(db, date: str, n: int | None) -> None:
    db.execute("INSERT INTO mfp_days (date, complete, food_entries, steps, synced_at) VALUES (?, 0, 0, ?, 't')",
               (date, n))


@pytest.fixture
def setup(db):
    """Targets from Dec 1 and a week of weigh-ins around 80 kg (mean 80.0)."""
    insert_targets(db, "2026-12-01")
    for date, kg in (("2026-12-01", 81.0), ("2026-12-03", 80.5), ("2026-12-05", 79.5), ("2026-12-07", 79.0),
                     ("2026-12-06", 70.0)):
        weigh(db, date, kg, outlier=int(kg == 70.0))
    return db


def test_none_before_any_targets(db):
    assert targets.day_target(db, DAY) is None
    insert_targets(db, "2026-12-08")
    assert targets.day_target(db, DAY) is None


def test_rest_day_at_the_step_goal_is_the_base(setup):
    steps(setup, DAY, 10_000)

    t = targets.day_target(setup, DAY)

    assert t["weight_kg"] == 80.0  # outlier left out
    assert t["steps"] == {"steps": 10_000, "goal": 10_000, "k": 0.0343, "kcal": 0}
    assert t["total_kcal"] == 2400
    assert t["macros"] == {"protein_g": 160, "fat_g": 64, "carbs_g": 296, "protein_g_per_kg": 2.0,
                                "fat_g_per_kg": 0.8, "weight_kg": 80.0}
    assert t["flags"] == []


def test_steps_above_and_below_the_goal(setup):
    steps(setup, DAY, 12_000)
    steps(setup, "2026-12-06", 7_000)

    above = targets.day_target(setup, DAY)
    assert above["steps"]["kcal"] == 69  # 0.03 x 80/70 x 2000 = 68.6
    assert above["total_kcal"] == 2469
    assert above["macros"]["carbs_g"] == 296 + 17  # the extra kcal go to carbs

    below = targets.day_target(setup, "2026-12-06")
    assert below["steps"]["kcal"] == -103  # 0.03 x 80.33/70 x -3000 = -103.3 (Dec 6 trend: 80.33)
    assert below["total_kcal"] == 2297


def test_lift_run_and_activity_day(setup):
    steps(setup, DAY, 10_000)
    setup.execute("INSERT INTO lift_sessions (id, date, name, first_seen_at, synced_at) "
                  "VALUES ('a', ?, 'Pull', 't', 't'), ('b', ?, 'Legs', 't', 't')", (DAY, DAY))
    setup.execute("INSERT INTO mfp_exercises (date, position, name, source, is_run, kcal) VALUES "
                  "(?, 0, 'Running', 'strava', 1, 412.4), (?, 1, 'Walking', 'mfp', 0, 150)", (DAY, DAY))
    setup.execute("INSERT INTO activities (date, name, kcal, created_at) VALUES (?, 'Wrestling', 600, 't')", (DAY,))

    t = targets.day_target(setup, DAY)

    assert t["lifting"] == {"sessions": 2, "kcal_each": 250, "kcal": 500}
    assert t["runs"] == {"items": [{"name": "Running", "kcal": 412}], "kcal": 412}  # as reported; no non-runs
    assert t["activities"] == {"items": [{"name": "Wrestling", "kcal": 600}], "kcal": 600}
    assert t["total_kcal"] == 2400 + 500 + 412 + 600


def test_a_past_day_uses_the_targets_in_force_then(setup):
    insert_targets(setup, "2026-11-01", base_kcal=2200, step_goal=8000, lifting_kcal=300)
    weigh(setup, "2026-11-10", 84.0)
    steps(setup, "2026-11-12", 9000)
    setup.execute("INSERT INTO lift_sessions (id, date, first_seen_at, synced_at) VALUES ('x', '2026-11-12', 't', 't')")

    t = targets.day_target(setup, "2026-11-12")

    assert t["base_kcal"] == 2200 and t["weight_kg"] == 84.0
    assert t["steps"]["kcal"] == 36  # 0.03 x 84/70 x 1000
    assert t["total_kcal"] == 2200 + 36 + 300
    assert targets.day_target(setup, "2026-12-01")["base_kcal"] == 2400


def test_a_day_without_steps_has_no_step_part_and_is_flagged(setup):
    t = targets.day_target(setup, DAY)  # no mfp_days row
    assert t["steps"]["kcal"] == 0 and t["steps"]["steps"] is None
    assert t["total_kcal"] == 2400 and t["flags"] == ["no_steps"]

    steps(setup, "2026-12-06", None)  # a synced day without a step count
    assert targets.day_target(setup, "2026-12-06")["flags"] == ["no_steps"]


def test_weight_falls_back_to_the_last_weigh_in_then_to_none(db):
    insert_targets(db, "2026-11-01")
    weigh(db, "2026-11-20", 82.0)
    assert targets.trend_weight(db, DAY) == 82.0
    assert targets.trend_weight(db, "2026-11-19") is None
    t = targets.day_target(db, "2026-11-19")
    assert t["macros"] is None and t["steps"]["k"] == 0.03 and "no_weight" in t["flags"]


def test_base_goal_is_a_rest_day_at_the_step_goal(setup):
    steps(setup, DAY, 15_000)  # the day's steps don't matter
    assert targets.base_goal(setup, DAY) == {"kcal": 2400, "protein_g": 160, "carbs_g": 296, "fat_g": 64}


def changes(db) -> list[tuple]:
    return [(r["what"], r["before"] and json.loads(r["before"]), r["after"] and json.loads(r["after"]), r["why"],
             r["source"]) for r in db.all("SELECT * FROM changes ORDER BY id")]


def test_set_targets_versions_and_logs_each_changed_field(db):
    with pytest.raises(ValueError, match="base_kcal"):
        targets.set_targets(db, NOW, {"protein_g_per_kg": 2.0}, why="start", source="web")

    first = targets.set_targets(db, NOW - datetime.timedelta(days=6), BASE, why="start", source="web")
    assert first["valid_from"] == "2026-12-01" and first["step_goal"] == 10_000  # schema defaults

    new = targets.set_targets(db, NOW, {"base_kcal": 2500, "step_goal": 10_000, "lifting_kcal": 200},
                              why="bulk week 3", source="coach")

    assert new["valid_from"] == DAY and new["base_kcal"] == 2500 and new["lifting_kcal"] == 200
    assert new["protein_g_per_kg"] == 2.0 and new["fat_g_per_kg"] == 0.8  # carried over
    assert targets.targets_on(db, "2026-12-06")["base_kcal"] == 2400  # the past keeps its numbers
    assert changes(db)[3:] == [("targets.base_kcal", 2400, 2500, "bulk week 3", "coach"),
                               ("targets.lifting_kcal", 250, 200, "bulk week 3", "coach")]  # step_goal unchanged
    assert [c[0] for c in changes(db)[:3]] == ["targets.base_kcal", "targets.protein_g_per_kg",
                                               "targets.fat_g_per_kg"]

    same = targets.set_targets(db, NOW, {"base_kcal": 2500}, why="again", source="coach")
    assert same["id"] == new["id"] and len(changes(db)) == 5  # nothing changed, nothing added

    again = targets.set_targets(db, NOW, {"base_kcal": 2450}, why="ok but 50 less", source="user")
    assert targets.targets_on(db, DAY)["id"] == again["id"] and again["base_kcal"] == 2450  # same day: newest wins

    with pytest.raises(ValueError, match="unknown"):
        targets.set_targets(db, NOW, {"surplus_kcal": 200}, why="x", source="coach")


def test_set_phase_ends_the_running_one_the_day_before(db):
    db.execute("INSERT INTO proposals (text, changes, created_at) VALUES ('bulk', '{}', 't')")
    cut = targets.set_phase(db, NOW, "cut", "2026-10-01", -0.5, why="summer", source="migration")

    bulk = targets.set_phase(db, NOW, "reverse_bulk", "2026-12-07", 0.2, note="slowly", why="cut done",
                             source="coach", proposal_id=1)

    assert targets.phase_on(db, "2026-12-06")["id"] == cut["id"]
    assert targets.phase_on(db, "2026-12-06")["end_date"] == "2026-12-06"
    assert targets.current(db, DAY)["phase"] == bulk and bulk["end_date"] is None and bulk["note"] == "slowly"
    log = changes(db)
    assert [c[0] for c in log] == ["phase.start", "phase.end", "phase.start"]
    assert log[1][2]["end_date"] == "2026-12-06" and log[2][2]["kind"] == "reverse_bulk"
    assert db.value("SELECT proposal_id FROM changes ORDER BY id DESC LIMIT 1") == 1

    with pytest.raises(ValueError):
        targets.set_phase(db, NOW, "bulk", "2026-12-07", why="x", source="coach")  # not after the running one
    with pytest.raises(ValueError):
        targets.set_phase(db, NOW, "diet", "2026-12-20", why="x", source="coach")

    ended = targets.end_phase(db, NOW, "2026-12-31", why="holidays", source="user")
    assert ended["end_date"] == "2026-12-31"
    assert targets.phase_on(db, "2027-01-01") is None
    assert targets.end_phase(db, NOW, why="again", source="user") is None


def test_current_before_anything(db):
    assert targets.current(db, DAY) == {"targets": None, "phase": None}
