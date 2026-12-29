"""Home on v2 data: food against the day's target, weight, steps, training and
the banner, plus the weight/steps/food details, in v1's JSON shape.

Worked example: targets from 1 Nov, base 2,400 kcal at 10,000 steps, P 2.0 /
F 0.8 g/kg, lifting 250 kcal, 0.03 kcal/step at 70 kg. Weigh-ins 80.7 kg
every day 24-30 Nov and 80.0 kg 1-7 Dec, so the trend on Mon 7 Dec is 80.0 kg
(k = 0.0343 kcal/step; P 160 g, F 64 g, carbs (2400 - 640 - 576) / 4 = 296 g)
and the weekly rate -0.7 kg. Check-ins on Sunday: the week of 7 Dec runs
Sun 6 - Sat 12 Dec. Today is Mon 7 Dec 09:00.
"""

import datetime
import json
from pathlib import Path

import pytest

from fa_coach2 import alerts, targets
from fa_coach2.data import WebError
from fa_coach2.sync import sync
from fa_coach2.views_home import food_detail, home, steps_detail, weight_detail
from tests2.fakes import exercise, food, run, session

SCHEMAS = Path(__file__).resolve().parents[1] / "coach-skills" / "schemas"  # v1's contract, while it exists
BASE = {"base_kcal": 2400, "protein_g_per_kg": 2.0, "fat_g_per_kg": 0.8}


def insert_targets(db, valid_from: str, **values) -> None:
    values = {**BASE, **values}
    db.execute(f"INSERT INTO targets (valid_from, {', '.join(values)}, created_at) "
               f"VALUES (?, {', '.join('?' * len(values))}, 't')", (valid_from, *values.values()))


def put(api, date: str, **values) -> None:
    api.days[date] = {**api.days.get(date, {}), **values}


@pytest.fixture(autouse=True)
def sunday_checkin(monkeypatch):
    monkeypatch.delenv("COACH_WEEKLY", raising=False)


@pytest.fixture
def weights(api):
    for n in range(24, 31):
        put(api, f"2026-11-{n}", weight_kg=80.7)
    for n in range(1, 8):
        put(api, f"2026-12-{n:02d}", weight_kg=80.0)
    return api


@pytest.fixture
async def setup(db, weights, clock):
    """Targets from 1 Nov and two weeks of weigh-ins, synced."""
    insert_targets(db, "2026-11-01")
    await sync(db, weights, clock.now())
    return db


async def view(db, api, clock, day: str | None = None) -> dict:
    await sync(db, api, clock.now())
    return home(db, {"day": day} if day else {}, clock.now())


# --- food ------------------------------------------------------------------------------


async def test_today_shows_eaten_against_the_daily_target_and_whats_left(setup, api, clock):
    put(api, "2026-12-07", steps=10_000, food=food(1980, protein_g=128, carbs_g=214, fat_g=61, fiber_g=19))

    h = await view(setup, api, clock)

    assert (h["date"], h["is_today"]) == ("2026-12-07", True)
    f = h["food"]
    assert f["kcal"] == {"eaten": 1980, "target": 2400, "left": 420}
    assert f["logged"] == "complete"
    assert f["build_up"] == {"base_kcal": 2400, "activity_kcal": 0, "surplus_kcal": 0, "total_kcal": 2400}
    assert f["macros"] == {
        "protein": {"eaten_g": 128, "target_g": 160},
        "carbs": {"eaten_g": 214, "target_g": 296},
        "fat": {"eaten_g": 61, "target_g": 64},
        "fiber": {"eaten_g": 19, "target_g": None, "target_max_g": None},
    }


async def test_a_day_with_nothing_logged_has_the_whole_target_left(setup, api, clock):
    put(api, "2026-12-07", steps=10_000)

    f = (await view(setup, api, clock))["food"]

    assert f["kcal"] == {"eaten": None, "target": 2400, "left": 2400}
    assert f["logged"] == "missing"
    assert f["macros"]["protein"] == {"eaten_g": None, "target_g": 160}


async def test_activity_is_everything_above_the_base(setup, api, clock):
    put(api, "2026-12-07", steps=12_000, exercises=[run(600, 8.0, 44, start="2026-12-07T07:00:00+01:00")])
    api.sessions = [session("s1", "2026-12-07", exercise("Bench Press", (80, 5)), hour=17)]
    setup.execute("INSERT INTO activities (date, name, kcal, created_at) VALUES ('2026-12-07', 'Wrestling', 500, 't')")

    h = await view(setup, api, clock)

    # steps 0.0343 x 2000 = 69, lifting 250, run 600, wrestling 500
    assert h["food"]["build_up"] == {"base_kcal": 2400, "activity_kcal": 1419, "surplus_kcal": 0,
                                     "total_kcal": 3819}
    lines = h["training"]["workouts"]["sessions"] + h["training"]["other_activities"]["sessions"]
    assert sum(s["kcal_counted"] for s in lines) + h["steps"]["kcal"] == 1419


async def test_a_past_day_shows_the_targets_in_force_then(setup, api, clock):
    insert_targets(setup, "2026-12-05", base_kcal=2500)
    put(api, "2026-12-04", steps=10_000, food=food(2300))
    put(api, "2026-12-05", steps=10_000, food=food(2300))

    before, after = await view(setup, api, clock, "2026-12-04"), await view(setup, api, clock, "2026-12-05")

    assert before["is_today"] is False
    assert before["food"]["kcal"] == {"eaten": 2300, "target": 2400, "left": 100}
    assert after["food"]["kcal"] == {"eaten": 2300, "target": 2500, "left": 200}


async def test_before_any_targets_food_has_no_target(db, weights, clock):
    put(weights, "2026-12-07", food=food(2000))

    f = (await view(db, weights, clock))["food"]

    assert f["kcal"] == {"eaten": 2000, "target": None, "left": None}
    assert f["build_up"] is None
    assert f["macros"]["fat"] == {"eaten_g": 60, "target_g": None}


async def test_fresh_after_a_sync_and_stale_past_36_hours(setup, api, clock):
    assert home(setup, {}, clock.now())["freshness"] == {
        "last_sync_at": "2026-12-07T09:00:00+01:00", "age_hours": 0.0, "stale": False}

    clock.advance(hours=37)

    assert home(setup, {}, clock.now())["freshness"]["stale"] is True


def test_never_synced_is_stale(db, clock):
    assert home(db, {}, clock.now())["freshness"] == {"last_sync_at": None, "age_hours": None, "stale": True}


async def test_food_detail_shows_the_check_in_week_so_far(setup, api, clock):
    put(api, "2026-12-06", steps=10_000, food=food(2600))
    put(api, "2026-12-07", steps=10_000, food=food(2000))
    await sync(setup, api, clock.now())

    d = food_detail(setup, {}, clock.now())

    assert (d["start"], d["end"], d["iso_week"]) == ("2026-12-06", "2026-12-12", "2026-W50")
    assert d["days"] == [
        {"date": "2026-12-06", "eaten_kcal": 2600, "target_kcal": 2400, "logged": "complete", "balance_kcal": None},
        {"date": "2026-12-07", "eaten_kcal": 2000, "target_kcal": 2400, "logged": "complete", "balance_kcal": None},
    ]
    assert d["so_far"] == {"days_logged": 2, "eaten_kcal": 4600, "target_kcal": 4800, "deviation_pct": -4.2,
                           "balance": {"kcal": None, "days": 0, "kg": None}}


async def test_food_detail_without_targets_lists_what_was_eaten(db, api, clock):
    put(api, "2026-12-06", food=food(2600))
    await sync(db, api, clock.now())

    d = food_detail(db, {}, clock.now())

    assert [x["eaten_kcal"] for x in d["days"]] == [2600, None]
    assert d["so_far"]["target_kcal"] is None and d["so_far"]["deviation_pct"] is None


# --- weight ------------------------------------------------------------------------------


async def test_weight_shows_the_weigh_in_the_weekly_rate_and_a_14_day_trend(setup, api, clock):
    w = (await view(setup, api, clock))["weight"]

    assert w["weigh_in"] == {"date": "2026-12-07", "kg": 80.0, "outlier": False}
    assert w["weekly_rate_kg"] == -0.7
    assert w["vs_band"] is None
    assert len(w["series"]) == 14 and w["series"][-1] == {"date": "2026-12-07", "trend_kg": 80.0}
    assert w["series"][-2] == {"date": "2026-12-06", "trend_kg": 80.1}


async def test_a_day_without_a_weigh_in_shows_the_last_one(setup, api, clock):
    clock.advance(days=2)

    w = (await view(setup, api, clock))["weight"]

    assert w["weigh_in"]["date"] == "2026-12-07"


async def test_an_outlier_is_marked_and_left_out_of_the_trend(setup, api, clock):
    put(api, "2026-12-07", weight_kg=90.0)

    h = await view(setup, api, clock)

    assert h["weight"]["weigh_in"] == {"date": "2026-12-07", "kg": 90.0, "outlier": True}
    assert h["weight"]["series"][-1]["trend_kg"] == 80.0


async def test_the_weight_detail_charts_4_weeks_by_default(setup, clock):
    d = weight_detail(setup, {}, clock.now())

    assert d["weeks"] == 4 and len(d["series"]) == 28
    assert d["series"][-1] == {"date": "2026-12-07", "kg": 80.0, "outlier": False, "trend_kg": 80.0,
                               "band_low_kg": None, "band_high_kg": None}
    assert (d["trend_kg"], d["weekly_rate_kg"], d["vs_band"], d["band"]) == (80.0, -0.7, None, None)
    assert d["recent"][0] == {"date": "2026-12-07", "kg": 80.0, "outlier": False}
    assert len(d["recent"]) == 14


@pytest.mark.parametrize(("weeks", "days"), [("1", 7), ("2", 14), ("12", 84), ("26", 182)])
async def test_the_weight_detail_takes_the_dropdowns_ranges(setup, clock, weeks, days):
    assert len(weight_detail(setup, {"weeks": weeks}, clock.now())["series"]) == days


async def test_all_time_starts_at_the_first_weigh_in(setup, clock):
    d = weight_detail(setup, {"weeks": "all"}, clock.now())

    assert d["weeks"] == "all" and d["series"][0]["date"] == "2026-11-24"


def test_an_unknown_range_is_refused(db, clock):
    with pytest.raises(WebError) as err:
        weight_detail(db, {"weeks": "3"}, clock.now())
    assert err.value.status == 400


async def test_waist_values_up_to_the_day_newest_first(setup, clock):
    for date, cm in (("2026-11-20", 88.0), ("2026-12-01", 87.0), ("2026-12-08", 86.0)):
        setup.execute("INSERT INTO measurements (date, kind, value, created_at) VALUES (?, 'waist_cm', ?, 't')",
                      (date, cm))
    setup.execute("INSERT INTO measurements (date, kind, value, created_at) VALUES ('2026-12-02', 'body_fat_pct', 15, 't')")

    assert weight_detail(setup, {}, clock.now())["waist"] == [{"date": "2026-12-01", "cm": 87.0},
                                                              {"date": "2026-11-20", "cm": 88.0}]


async def test_the_weeks_prediction_follows_the_phases_goal_rate(setup, clock):
    targets.set_phase(setup, clock.now(), "cut", "2026-11-01", goal_rate_kg_week=-0.5, why="t", source="user")

    p = weight_detail(setup, {}, clock.now())["prediction"]

    # trend on Sat 5 Dec: (80.7 x 2 + 80.0 x 5) / 7 = 80.2; minus 0.5
    assert p == {"start": "2026-12-06", "end": "2026-12-12", "predicted_kg": 79.7, "actual_kg": 80.0,
                 "difference_kg": 0.3, "complete": False}


async def test_no_prediction_without_a_phase_goal_rate(setup, clock):
    assert weight_detail(setup, {}, clock.now())["prediction"] is None
    targets.set_phase(setup, clock.now(), "maintenance", "2026-11-01", why="t", source="user")
    assert weight_detail(setup, {}, clock.now())["prediction"] is None


# --- steps ---------------------------------------------------------------------------------


async def test_below_the_goal_shows_the_steps_to_go_and_the_kcal_so_far(setup, api, clock):
    put(api, "2026-12-07", steps=4000)

    s = (await view(setup, api, clock))["steps"]

    assert s == {"tracked": True, "steps": 4000, "goal": 10_000, "to_go": 6000, "kcal": -206,
                 "run_steps_removed": 0, "provisional": True}


async def test_above_the_goal_adds_kcal_and_a_run_leaves_its_steps_out(setup, api, clock):
    put(api, "2026-12-07", steps=13_000, run_steps_removed=5000)

    s = (await view(setup, api, clock))["steps"]

    assert (s["to_go"], s["kcal"], s["run_steps_removed"]) == (0, 103, 5000)


async def test_a_day_without_a_step_count_is_not_tracked(setup, api, clock):
    s = (await view(setup, api, clock))["steps"]

    assert s == {"tracked": False, "steps": None, "goal": 10_000, "to_go": None, "kcal": None,
                 "run_steps_removed": 0, "provisional": True}


async def test_a_past_day_is_final_with_the_goal_in_force_then(setup, api, clock):
    insert_targets(setup, "2026-12-07", step_goal=12_000)
    put(api, "2026-12-06", steps=11_000)

    past = (await view(setup, api, clock, "2026-12-06"))["steps"]

    assert (past["goal"], past["to_go"], past["provisional"]) == (10_000, 0, False)
    assert home(setup, {}, clock.now())["steps"]["goal"] == 12_000


async def test_before_any_targets_steps_have_no_kcal(db, api, clock):
    put(api, "2026-12-07", steps=8000)

    s = (await view(db, api, clock))["steps"]

    assert (s["tracked"], s["goal"], s["kcal"]) == (True, 10_000, None)


async def test_the_steps_detail_shows_the_14_days_ending_on_the_day(setup, api, clock):
    put(api, "2026-12-07", steps=12_000)
    put(api, "2026-12-06", steps=8000)
    put(api, "2026-11-23", steps=20_000)  # 15 days back: outside
    await sync(setup, api, clock.now())

    d = steps_detail(setup, {}, clock.now())

    assert (d["date"], d["goal"], len(d["days"])) == ("2026-12-07", 10_000, 14)
    assert d["days"][0]["date"] == "2026-11-24"
    assert d["days"][-1] == {"date": "2026-12-07", "tracked": True, "steps": 12_000, "kcal": 69,
                             "run_steps_removed": 0}
    assert (d["average_steps"], d["days_tracked"], d["days_at_goal"]) == (10_000, 2, 1)


# --- training --------------------------------------------------------------------------------


async def test_a_lifting_day_lists_its_hevy_sessions_with_their_prs(setup, api, clock):
    api.sessions = [
        session("a", "2026-12-03", exercise("Bench Press", (80, 5)), exercise("Squat", (100, 5))),
        session("b", "2026-12-07", exercise("Bench Press", (82.5, 5), (40, 12)), exercise("Squat", (100, 5)),
                hour=17, name="Push"),
    ]

    t = (await view(setup, api, clock))["training"]

    assert t["workouts"]["sessions"] == [
        {"type": "lift", "name": "Push", "time": "17:30", "minutes": 60, "distance_km": None,
         "pace_s_per_km": None, "kcal_counted": 250, "prs": 1}]
    assert t["workouts"]["summary"] is None
    assert t["other_activities"] == {"sessions": []}


async def test_runs_get_a_pace_and_reported_activities_their_kcal(setup, api, clock):
    put(api, "2026-12-07", exercises=[run(600, 8.0, 44, start="2026-12-07T07:00:00+01:00")])
    setup.execute("INSERT INTO activities (date, name, kcal, created_at) VALUES ('2026-12-07', 'Wrestling', 500, 't')")

    other = (await view(setup, api, clock))["training"]["other_activities"]["sessions"]

    assert other == [
        {"type": "run", "name": "Running (jogging)", "time": "07:00", "minutes": 44, "distance_km": 8.0,
         "pace_s_per_km": 330, "kcal_counted": 600},
        {"type": "other", "name": "Wrestling", "time": None, "minutes": None, "distance_km": None,
         "pace_s_per_km": None, "kcal_counted": 500},
    ]


async def test_before_any_targets_no_line_adds_kcal(db, api, clock):
    api.sessions = [session("a", "2026-12-07", exercise("Bench Press", (80, 5)))]

    t = (await view(db, api, clock))["training"]

    assert t["workouts"]["sessions"][0]["kcal_counted"] is None


async def test_the_strength_trend_rises_with_heavier_sessions(setup, api, clock):
    api.sessions = [session("a", "2026-12-01", exercise("Bench Press", (80, 5))),  # synced: the last 7 days
                    session("b", "2026-12-07", exercise("Bench Press", (84, 5)))]

    trend = (await view(setup, api, clock))["training"]["workouts"]["strength_trend"]

    assert (trend["window_days"], trend["start"], trend["end"]) == (28, "2026-11-24", "2026-12-07")
    assert trend["points"][-1] == {"date": "2026-12-07", "pct": 105.0}
    assert trend["points"][-2]["pct"] is None  # one session in the window
    # 6 days apart: measured over a week at least
    assert (trend["rate_pct_per_week"], trend["direction"], trend["lifts"], trend["lifts_trained"]) == (
        5.0, "rising", 1, 1)


async def test_without_lifts_there_is_no_trend_and_no_workout(setup, api, clock):
    t = (await view(setup, api, clock))["training"]

    assert t["workouts"]["sessions"] == []
    s = t["workouts"]["strength_trend"]
    assert (s["rate_pct_per_week"], s["direction"], s["lifts_trained"]) == (None, None, 0)


# --- banner ------------------------------------------------------------------------------------


def test_nothing_open_shows_no_banner(db, clock):
    assert home(db, {}, clock.now())["banner"] is None


def test_open_proposals_and_alerts_show_on_today_only(db, clock):
    db.execute("INSERT INTO proposals (text, changes, status, created_at) VALUES "
               "('Base 2,400 → 2,300 kcal', '{}', 'open', '2026-12-06T18:00:00+01:00'),"
               "('Old', '{}', 'declined', '2026-11-29T18:00:00+01:00')")
    alerts.open(db, "stale:mfp", "MFP hasn't synced since Sat 5 Dec 08:00.", clock.now())

    b = home(db, {}, clock.now())["banner"]

    assert b == {
        "proposals": [{"id": 1, "text": "Base 2,400 → 2,300 kcal", "created_at": "2026-12-06T18:00:00+01:00"}],
        "alerts": [{"key": "stale:mfp", "text": "MFP hasn't synced since Sat 5 Dec 08:00.",
                    "opened_at": "2026-12-07T09:00:00+01:00"}],
    }
    assert home(db, {"day": "2026-12-06"}, clock.now())["banner"] is None


def test_the_banner_goes_once_the_alert_is_resolved(db, clock):
    alerts.open(db, "model", "The model isn't answering.", clock.now())
    alerts.resolve(db, "model", clock.now())

    assert home(db, {}, clock.now())["banner"] is None


# --- v1's contract -------------------------------------------------------------------------------


@pytest.mark.skipif(not SCHEMAS.exists(), reason="v1's schemas are gone")
async def test_every_view_still_matches_v1s_schemas(setup, api, clock):
    from jsonschema import Draft202012Validator, FormatChecker
    from referencing import Registry, Resource

    put(api, "2026-12-07", steps=8000, food=food(2000), exercises=[run(600, 8.0, 44)])
    api.sessions = [session("a", "2026-12-03", exercise("Bench Press", (80, 5))),
                    session("b", "2026-12-07", exercise("Bench Press", (82.5, 5)))]
    setup.execute("INSERT INTO measurements (date, kind, value, created_at) VALUES ('2026-12-01', 'waist_cm', 87, 't')")
    targets.set_phase(setup, clock.now(), "cut", "2026-11-01", goal_rate_kg_week=-0.5, why="t", source="user")
    h = await view(setup, api, clock)
    schemas = {p.name: json.loads(p.read_text()) for p in SCHEMAS.glob("*.schema.json")}
    registry = Registry().with_resources((n, Resource.from_contents(s)) for n, s in schemas.items())

    def errors(instance, name):
        validator = Draft202012Validator(schemas[f"{name}.schema.json"], registry=registry,
                                         format_checker=FormatChecker())
        return [f"{name} {list(e.absolute_path)}: {e.message}" for e in validator.iter_errors(instance)]

    now = clock.now()
    found = errors(h, "web_home")
    for key in ("food", "weight", "steps", "training"):
        found += errors(h[key], f"web_home_{key}")
    found += errors(food_detail(setup, {}, now), "web_home_food_detail")
    found += errors(weight_detail(setup, {}, now), "web_home_weight_detail")
    found += errors(steps_detail(setup, {}, now), "web_home_steps_detail")
    assert found == []
