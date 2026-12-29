"""The Training page views: best set and e1RM per session, PR, series,
activities, lift detail."""

import datetime

import pytest

from fa_coach2 import sync, views_training
from tests2.fakes import TZ, exercise, mfp_day, run, session

NOW = datetime.datetime(2026, 12, 29, 9, 0, tzinfo=TZ)


def store(db, *sessions) -> None:
    for s in sessions:
        sync._store_session(db, s, NOW)


def warmup(ex: dict, *positions: int) -> dict:
    for i in positions:
        ex["sets"][i]["type"] = "warmup"
    return ex


def test_e1rm_is_epley_on_the_heaviest_working_set(db):
    # 120 x 2 is out of the rep range, 60 x 10 a warm-up: the best set is 100 x 5, not the higher-e1RM 90 x 10.
    store(db, session("s1", "2026-12-20", warmup(exercise("Squat", (60, 10), (100, 5), (90, 10), (120, 2)), 0)))

    lift = views_training.training(db, {}, NOW)["lifts"][0]

    assert lift["latest"] == {"load_kg": 100, "reps": 5, "effective_load_kg": 100, "e1rm_kg": 116.7}
    assert lift["last_date"] == "2026-12-20"


def test_warmups_never_count(db):
    store(db, session("s1", "2026-12-20", warmup(exercise("Squat", (140, 5), (100, 5)), 0)))

    assert views_training.training(db, {}, NOW)["lifts"][0]["latest"]["load_kg"] == 100


def test_a_session_without_working_sets_has_no_best(db):
    store(db, session("s1", "2026-12-20", exercise("Squat", (100, 3))))

    lift = views_training.training(db, {}, NOW)["lifts"][0]

    assert lift["latest"] is None and lift["pr"] is None and lift["series"] == []


def test_pr_series_and_listing(db):
    store(db,
          session("old", "2026-06-01", exercise("Bench Press", (110, 5))),  # PR, before the 16 weeks
          session("a", "2026-12-01", exercise("Bench Press", (90, 8))),
          session("b", "2026-12-08", exercise("Bench Press", (92.5, 8)), exercise("Row", (70, 10))),
          session("gone", "2026-08-01", exercise("Deadlift", (150, 5))))  # not trained in 16 weeks

    view = views_training.training(db, {}, NOW)

    assert [x["name"] for x in view["lifts"]] == ["Bench Press", "Row"]
    bench = view["lifts"][0]
    assert bench["id"] == "bench-press"
    assert bench["pr"] == {"date": "2026-06-01", "load_kg": 110, "reps": 5, "effective_load_kg": 110,
                           "e1rm_kg": 128.3}
    assert bench["series"] == [{"date": "2026-06-01", "e1rm_kg": 128.3}, {"date": "2026-12-01", "e1rm_kg": 114.0},
                               {"date": "2026-12-08", "e1rm_kg": 117.2}]
    assert bench["latest"]["load_kg"] == 92.5


def test_bodyweight_lifts_add_the_trend_weight(db):
    db.execute("INSERT INTO weigh_ins (date, weight_kg, synced_at) VALUES ('2026-12-19', 80, 't')")
    store(db, session("s1", "2026-12-20", exercise("Pull Up", (10, 6), (None, 10), exercise_type="bodyweight_reps")))

    lift = views_training.training(db, {}, NOW)["lifts"][0]

    assert lift["bodyweight"] is True
    assert lift["latest"] == {"load_kg": 10, "reps": 6, "effective_load_kg": 90.0, "e1rm_kg": 108.0}


def add_day(db, date: str, *exercises: dict) -> None:
    sync._store_day(db, mfp_day(date, exercises=list(exercises)), NOW)


def test_activities_runs_and_reported_newest_first(db):
    add_day(db, "2026-12-20", run(612.4, 10.0, 55.0))
    add_day(db, "2026-12-27", run(300, 5.0, 26.0), {**run(100, 0, 0), "name": "Walking", "run": False})
    add_day(db, "2026-11-20", run(500, 8.0, 45.0))  # older than 28 days
    db.execute("INSERT INTO activities (date, name, kcal, created_at) VALUES ('2026-12-22', 'Wrestling', 650.4, 't')")

    acts = views_training.training(db, {}, NOW)["activities"]

    assert acts == [
        {"date": "2026-12-27", "kind": "run", "name": "Running (jogging)", "distance_km": 5.0, "minutes": 26.0,
         "pace_min_km": 5.2, "kcal": 300},
        {"date": "2026-12-22", "kind": "reported", "name": "Wrestling", "distance_km": None, "minutes": None,
         "pace_min_km": None, "kcal": 650},
        {"date": "2026-12-20", "kind": "run", "name": "Running (jogging)", "distance_km": 10.0, "minutes": 55.0,
         "pace_min_km": 5.5, "kcal": 612},
    ]


def test_lift_detail(db):
    store(db,
          session("a", "2026-12-01", exercise("Squat", (100, 5))),
          session("b", "2026-12-08", warmup(exercise("Squat", (60, 8), (105, 5)), 0)),
          session("c", "2026-12-15", exercise("Squat", (100, 3))),  # no working set
          session("d", "2026-12-22", exercise("Squat", (102.5, 5)), exercise("Row", (70, 10))))

    view = views_training.lift(db, {"id": "squat"}, NOW)

    assert view["name"] == "Squat" and view["last_date"] == "2026-12-22"
    assert view["pr"]["date"] == "2026-12-08" and view["pr"]["e1rm_kg"] == 122.5
    assert view["series"] == [{"date": "2026-12-01", "e1rm_kg": 116.7, "pr": False},
                              {"date": "2026-12-08", "e1rm_kg": 122.5, "pr": True},
                              {"date": "2026-12-22", "e1rm_kg": 119.6, "pr": False}]
    assert [s["date"] for s in view["sessions"]] == ["2026-12-22", "2026-12-15", "2026-12-08", "2026-12-01"]
    b = view["sessions"][2]
    assert b["session_id"] == "b" and b["pr"] is True
    assert b["sets"] == [{"type": "warmup", "weight_kg": 60, "reps": 8}, {"type": "normal", "weight_kg": 105, "reps": 5}]
    assert view["sessions"][1]["best"] is None


def test_lift_detail_unknown_id(db):
    with pytest.raises(LookupError):
        views_training.lift(db, {"id": "nope"}, NOW)
