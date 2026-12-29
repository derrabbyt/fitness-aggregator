"""Sync: MFP days and Hevy sessions from the api into the coach db; first 16
weeks in 4-week chunks, then only what's new or recent."""

import datetime

from fa_coach2.sync import sync
from tests2.fakes import exercise, food, run, session

D = datetime.date


def state(db, source):
    return dict(db.one("SELECT * FROM sync_state WHERE source = ?", (source,)))


async def test_first_sync_loads_16_weeks_in_4_week_chunks(db, api, clock):
    api.days["2026-08-18"] = {"food": food(2100, complete=True), "weight_kg": 80.0, "steps": 9000}
    api.days["2026-12-05"] = {"food": food(2400), "weight_kg": 81.2, "steps": 12000, "run_steps_removed": 4100,
                              "exercises": [run(600, 8.2, 45, start="2026-12-05T08:00:00+01:00")]}
    api.sessions = [
        session("old", "2026-08-17", exercise("Bench Press", (80, 5))),
        session("w1", "2026-08-18", exercise("Bench Press", (80, 5), (82.5, 3))),
        session("w2", "2026-12-06", exercise("Pull Up", (None, 8), exercise_type="bodyweight_reps")),
    ]

    await sync(db, api, clock.now())

    assert api.ranges("mfp_days") == [("2026-08-18", "2026-09-14"), ("2026-09-15", "2026-10-12"),
                                      ("2026-10-13", "2026-11-09"), ("2026-11-10", "2026-12-07")]
    assert api.ranges("hevy_sessions") == [("2026-08-18", "2026-12-07")]
    assert db.value("SELECT COUNT(*) FROM mfp_days") == 112
    first = db.one("SELECT * FROM mfp_days WHERE date = '2026-08-18'")
    assert (first["kcal"], first["complete"], first["food_entries"], first["steps"]) == (2100, 1, 8, 9000)
    dec5 = db.one("SELECT * FROM mfp_days WHERE date = '2026-12-05'")
    assert (dec5["steps"], dec5["run_steps_removed"], dec5["complete"]) == (12000, 4100, 0)
    assert [tuple(r) for r in db.all("SELECT date, is_run, kcal, distance_km, minutes, start_at FROM mfp_exercises")] == [
        ("2026-12-05", 1, 600, 8.2, 45, "2026-12-05T08:00:00+01:00")]
    assert db.one("SELECT kcal FROM mfp_days WHERE date = '2026-12-07'")["kcal"] is None  # nothing eaten yet
    assert [tuple(r) for r in db.all("SELECT date, weight_kg FROM weigh_ins ORDER BY date")] == [
        ("2026-08-18", 80.0), ("2026-12-05", 81.2)]

    assert [r[0] for r in db.all("SELECT id FROM lift_sessions ORDER BY date")] == ["w1", "w2"]
    assert [tuple(r) for r in db.all("SELECT exercise_position, position, weight_kg, reps FROM lift_sets"
                                     " WHERE session_id = 'w1' ORDER BY position")] == [(0, 0, 80, 5), (0, 1, 82.5, 3)]
    assert db.value("SELECT exercise_type FROM lift_exercises WHERE session_id = 'w2'") == "bodyweight_reps"

    mfp, hevy = state(db, "mfp"), state(db, "hevy")
    assert mfp["last_success_at"] == mfp["last_attempt_at"] == clock.now().isoformat()
    assert (mfp["synced_through"], mfp["last_count"], mfp["last_error"]) == ("2026-12-07", 112, None)
    assert (hevy["last_count"], hevy["last_new"], hevy["full_read_on"]) == (2, 2, "2026-12-07")


async def test_later_syncs_fetch_only_new_and_recent_days(db, api, clock):
    api.sessions = [session("w1", "2026-12-03", exercise("Squat", (100, 5)))]
    await sync(db, api, clock.now())
    api.calls.clear()

    api.days["2026-12-02"] = {"food": food(2600)}  # late edit, six days back
    api.sessions = [session("w2", "2026-12-08", exercise("Squat", (102.5, 5)))]  # w1 deleted in Hevy
    await sync(db, api, clock.advance(days=1))

    assert api.ranges("mfp_days") == [("2026-12-02", "2026-12-08")]
    assert api.ranges("hevy_sessions") == [("2026-12-02", "2026-12-08")]
    assert db.value("SELECT kcal FROM mfp_days WHERE date = '2026-12-02'") == 2600
    assert [r[0] for r in db.all("SELECT id FROM lift_sessions")] == ["w2"]
    assert db.value("SELECT COUNT(*) FROM lift_sets WHERE session_id = 'w1'") == 0


async def test_once_a_week_hevy_is_re_read_over_the_whole_history(db, api, clock):
    await sync(db, api, clock.now())  # Mon 7 Dec
    api.calls.clear()
    api.sessions = [session("late", "2026-11-17", exercise("Squat", (100, 5)))]  # logged three weeks late

    await sync(db, api, clock.advance(days=6))  # Sun 13 Dec: the usual re-read
    await sync(db, api, clock.advance(days=1))  # Mon 14 Dec: a week on, the whole window
    await sync(db, api, clock.advance(hours=1))  # then the usual re-read again

    assert api.ranges("hevy_sessions") == [("2026-12-07", "2026-12-13"), ("2026-08-25", "2026-12-14"),
                                           ("2026-12-08", "2026-12-14")]
    assert [r[0] for r in db.all("SELECT id FROM lift_sessions")] == ["late"]
    assert api.ranges("mfp_days") == [("2026-12-07", "2026-12-13"), ("2026-12-08", "2026-12-14"),
                                      ("2026-12-08", "2026-12-14")]  # MFP keeps its 7-day re-read


async def test_a_sync_after_a_long_gap_resumes_where_it_stopped(db, api, clock):
    await sync(db, api, clock.now())
    api.calls.clear()

    await sync(db, api, clock.advance(days=20))

    assert api.ranges("mfp_days") == [("2026-12-08", "2026-12-27")]


async def test_a_failed_source_keeps_its_place_and_the_other_still_syncs(db, api, clock):
    first = clock.now().isoformat()
    await sync(db, api, clock.now())
    api.calls.clear()
    api.fail = {"mfp_days"}
    api.sessions = [session("w2", "2026-12-09", exercise("Squat", (102.5, 5)))]

    await sync(db, api, clock.advance(days=3))

    mfp = state(db, "mfp")
    assert mfp["last_attempt_at"] == clock.now().isoformat() and mfp["last_success_at"] == first
    assert mfp["last_error"] == "the sync failed (RuntimeError)"
    assert state(db, "hevy")["last_success_at"] == clock.now().isoformat()
    assert [r[0] for r in db.all("SELECT id FROM lift_sessions")] == ["w2"]

    api.fail = set()
    api.calls.clear()
    await sync(db, api, clock.advance(days=10))

    assert api.ranges("mfp_days") == [("2026-12-08", "2026-12-20")]
    assert state(db, "mfp")["last_error"] is None


async def test_a_day_mfp_could_not_read_is_skipped_and_named(db, api, clock):
    api.days["2026-12-06"] = {"error": "MFP day failed (HTTPError)"}
    api.days["2026-12-05"] = {"food": food(2300)}

    await sync(db, api, clock.now())

    dates = [r[0] for r in db.all("SELECT date FROM mfp_days WHERE date >= '2026-12-05' ORDER BY date")]
    assert dates == ["2026-12-05", "2026-12-07"]
    mfp = state(db, "mfp")
    assert mfp["last_success_at"] == clock.now().isoformat()  # a partial day is a warning, not a failure
    assert mfp["last_error"] == "MFP couldn't read 2026-12-06"


async def test_a_chunk_with_no_readable_day_fails_the_run_and_the_next_resumes_there(db, api, clock):
    day = D(2026, 10, 13)
    while day <= D(2026, 11, 9):  # the whole third chunk
        api.days[day.isoformat()] = {"error": "MFP day failed (HTTPError)"}
        day += datetime.timedelta(days=1)

    await sync(db, api, clock.now())

    mfp = state(db, "mfp")
    assert mfp["last_success_at"] is None and mfp["synced_through"] == "2026-10-12"
    assert mfp["last_error"] == "MFP couldn't read any day from 2026-10-13 to 2026-11-09"
    assert db.value("SELECT COUNT(*) FROM mfp_days") == 56

    api.days.clear()
    api.calls.clear()
    await sync(db, api, clock.advance(hours=1))

    assert api.ranges("mfp_days") == [("2026-10-13", "2026-11-09"), ("2026-11-10", "2026-12-07")]
    assert db.value("SELECT COUNT(*) FROM mfp_days") == 112


def outliers(db):
    return [r[0] for r in db.all("SELECT date FROM weigh_ins WHERE outlier = 1 ORDER BY date")]


async def test_a_typo_far_from_its_neighbours_is_marked_and_a_spike_is_not(db, api, clock):
    weights = {"2026-11-23": 80.0, "2026-11-24": 80.2, "2026-11-25": 80.1, "2026-11-26": 83.7,  # typo
               "2026-11-27": 80.3, "2026-11-28": 80.2, "2026-11-29": 80.4,
               "2026-12-01": 80.0, "2026-12-02": 80.2, "2026-12-03": 82.7, "2026-12-04": 80.3}  # real spike
    for day, kg in weights.items():
        api.days[day] = {"weight_kg": kg}

    await sync(db, api, clock.now())

    assert outliers(db) == ["2026-11-26"]
    assert db.value("SELECT weight_kg FROM weigh_ins WHERE date = '2026-11-26'") == 83.7  # kept, only marked


async def test_an_outlier_corrected_in_mfp_is_no_longer_marked(db, api, clock):
    for day, kg in {"2026-12-02": 80.0, "2026-12-03": 80.2, "2026-12-04": 84.0, "2026-12-05": 80.1}.items():
        api.days[day] = {"weight_kg": kg}
    await sync(db, api, clock.now())
    assert outliers(db) == ["2026-12-04"]

    api.days["2026-12-04"] = {"weight_kg": 80.3}
    await sync(db, api, clock.advance(hours=4))

    assert outliers(db) == []


async def test_a_quick_refresh_reads_today_and_yesterday_and_still_fills_a_gap(db, api, clock):
    await sync(db, api, clock.now())
    api.calls.clear()

    await sync(db, api, clock.advance(hours=2), recheck_days=2)
    assert api.ranges("mfp_days") == [("2026-12-06", "2026-12-07")]
    assert api.ranges("hevy_sessions") == [("2026-12-06", "2026-12-07")]

    api.calls.clear()
    await sync(db, api, clock.advance(days=4), recheck_days=2)  # days 8-10 never synced: read too
    assert api.ranges("mfp_days") == [("2026-12-08", "2026-12-11")]


async def test_a_fast_sync_keeps_complete_and_entries_until_a_full_sync(db, api, clock):
    api.days["2026-12-07"] = {"food": food(2400, complete=True, entries=12)}
    await sync(db, api, clock.now())
    api.days["2026-12-07"] = {"food": food(2650, complete=True, entries=14)}  # a snack added

    await sync(db, api, clock.advance(minutes=5), recheck_days=1, fast=True)
    row = db.one("SELECT kcal, complete, food_entries FROM mfp_days WHERE date = '2026-12-07'")
    assert (row["kcal"], row["complete"], row["food_entries"]) == (2650, 1, 12)  # new totals, old flags
    assert [c[1]["fast"] for c in api.calls if c[0] == "mfp_days"][-1] is True

    await sync(db, api, clock.advance(minutes=1), recheck_days=1)
    assert db.value("SELECT food_entries FROM mfp_days WHERE date = '2026-12-07'") == 14


async def test_a_fast_refresh_with_a_gap_reads_exactly(db, api, clock):
    await sync(db, api, clock.now(), recheck_days=1, fast=True)  # never synced: 16 weeks, exactly
    assert {c[1]["fast"] for c in api.calls if c[0] == "mfp_days"} == {False}
