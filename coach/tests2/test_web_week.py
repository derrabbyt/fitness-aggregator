"""The Week page on v2 data: the check-in week holding the day, its number
blocks in v1's JSON shape, the weekly message as sent and the week's
proposals with their outcome.

Worked example (as test_web_home): targets from 1 Nov, base 2,400 kcal at
10,000 steps. Weigh-ins 80.7 kg every day 24-30 Nov and 80.0 kg 1-7 Dec.
Sunday 18:00 check-ins, so the week of 3 Dec runs Sun 29 Nov - Sat 5 Dec and
the check-in on Sun 6 Dec looks back at it. Today is Mon 7 Dec 09:00.
"""

import datetime
import json
from pathlib import Path

import pytest

from fa_coach2 import proposals
from fa_coach2.coach import Coach
from fa_coach2.main import build_agent
from fa_coach2.sync import sync
from fa_coach2.views_week import week
from fa_coach2.web import Web
from tests2.fakes import TZ, FakeOutbox, exercise, food, session, text, tool_use

SCHEMAS = Path(__file__).resolve().parents[1] / "coach-skills" / "schemas"  # v1's contract, while it exists
BASE = {"base_kcal": 2400, "protein_g_per_kg": 2.0, "fat_g_per_kg": 0.8}
RUN_AT = "2026-12-06T18:00:00+01:00"  # the weekly run after 29 Nov - 5 Dec


def at(day: int, hour: int, minute: int = 0) -> datetime.datetime:
    return datetime.datetime(2026, 12, day, hour, minute, tzinfo=TZ)


def put(api, date: str, **values) -> None:
    api.days[date] = {**api.days.get(date, {}), **values}


@pytest.fixture(autouse=True)
def sunday_checkin(monkeypatch):
    monkeypatch.delenv("COACH_WEEKLY", raising=False)


@pytest.fixture
async def setup(db, api, clock):
    db.execute("INSERT INTO targets (valid_from, base_kcal, protein_g_per_kg, fat_g_per_kg, created_at)"
               " VALUES ('2026-11-01', 2400, 2.0, 0.8, 't')")
    for n in range(24, 31):
        put(api, f"2026-11-{n}", weight_kg=80.7)
    for n in range(1, 8):
        put(api, f"2026-12-{n:02d}", weight_kg=80.0)
    await sync(db, api, clock.now())
    return db


async def resync(db, api, now) -> None:
    """Sync again from scratch, so days older than the recheck window are read too."""
    db.execute("DELETE FROM sync_state")
    await sync(db, api, now)


def ran_weekly(db, day: str = "2026-12-06", at: str = RUN_AT) -> None:
    db.execute("INSERT INTO schedule_runs (slot, at) VALUES (?, ?)", (f"weekly:{day}", at))


# --- which week ----------------------------------------------------------------------------


async def test_the_week_holding_the_day_runs_from_the_checkin_weekday(setup, clock):
    w = week(setup, {"day": "2026-12-03"}, clock.now())

    assert (w["start"], w["end"], w["iso_week"], w["is_current"]) == ("2026-11-29", "2026-12-05", "2026-W49", False)
    assert (w["prev_start"], w["next_start"]) == ("2026-11-22", "2026-12-06")
    assert w["checkin_at"] == "2026-12-06T18:00:00+01:00"  # not run: when it was due


async def test_by_default_the_week_in_progress(setup, clock):
    w = week(setup, {}, clock.now())

    assert (w["start"], w["end"], w["is_current"], w["next_start"]) == ("2026-12-06", "2026-12-12", True, None)
    assert w["message"] is None
    assert w["checkin_at"] == "2026-12-13T18:00:00+01:00"


async def test_by_default_the_week_just_looked_back_at_through_the_day_after_its_checkin(setup, clock):
    ran_weekly(setup)

    assert week(setup, {}, clock.now())["start"] == "2026-11-29"  # Monday, the day after
    assert week(setup, {}, at(8, 9))["start"] == "2026-12-06"
    assert week(setup, {"day": "2026-12-07"}, clock.now())["start"] == "2026-12-06"  # an explicit day is that day


async def test_no_earlier_week_before_the_first_data(setup, clock):
    assert week(setup, {"day": "2026-11-24"}, clock.now())["prev_start"] is None


async def test_the_route(setup, clock, tmp_path):
    async def refresh(now):
        pass

    app = Web(db=setup, state_dir=tmp_path, refresh=refresh, now=clock.now)
    r = await app.handle("GET", "/api/coach/week", {"day": "2026-12-03"})

    assert r.status_code == 200
    assert json.loads(r.body)["start"] == "2026-11-29"
    assert (await app.handle("GET", "/api/coach/week", {"day": "2026-12-08"})).status_code == 400


# --- weight --------------------------------------------------------------------------------


async def test_a_finished_weeks_weight_is_its_trend_and_rate_over_the_week(setup, clock):
    w = week(setup, {"day": "2026-12-03"}, clock.now())["weight"]

    assert (w["source"], w["rate_window"], w["days"], w["weigh_ins"]) == ("check_in", "week", 7, 7)
    # 29 Nov - 5 Dec: (2 x 80.7 + 5 x 80.0) / 7 = 80.2; 22-28 Nov: 80.7
    assert (w["trend_kg"], w["prev_trend_kg"], w["weekly_rate_kg"]) == (80.2, 80.7, -0.5)
    assert (w["band"], w["vs_band"], w["weigh_ins_needed"]) == (None, None, None)
    assert [s["date"] for s in w["series"]][::7] == ["2026-11-28", "2026-12-05"]
    assert w["series"][-1] == {"date": "2026-12-05", "kg": 80.0, "outlier": False, "trend_kg": 80.2,
                               "band_low_kg": None, "band_high_kg": None}


async def test_the_week_in_progress_shows_its_weight_so_far_with_the_last_7_days_rate(setup, clock):
    w = week(setup, {}, clock.now())["weight"]

    assert (w["source"], w["rate_window"], w["days"], w["weigh_ins"]) == ("so_far", "last_7_days", 2, 2)
    assert (w["trend_kg"], w["weekly_rate_kg"]) == (80.0, -0.7)
    assert [s["date"] for s in w["series"]] == ["2026-12-05", "2026-12-06", "2026-12-07"]


async def test_outliers_are_marked_and_not_counted(setup, clock):
    setup.execute("UPDATE weigh_ins SET outlier = 1 WHERE date = '2026-12-02'")

    w = week(setup, {"day": "2026-12-03"}, clock.now())["weight"]

    assert w["weigh_ins"] == 6
    assert next(s for s in w["series"] if s["date"] == "2026-12-02")["outlier"] is True


# --- intake --------------------------------------------------------------------------------


async def test_intake_is_each_day_against_its_target_and_the_averages_of_the_logged_days(setup, api, clock):
    for n in (29, 30):
        put(api, f"2026-11-{n}", steps=10_000, food=food(2300))
    for n in range(1, 5):
        put(api, f"2026-12-0{n}", steps=10_000, food=food(2300, protein_g=160))
    put(api, "2026-12-05", steps=12_000)  # nothing logged
    await resync(setup, api, clock.now())

    i = week(setup, {"day": "2026-12-05"}, clock.now())["intake"]

    assert i["source"] == "check_in"
    assert [(d["date"][-2:], d["eaten_kcal"], d["target_kcal"], d["logged"]) for d in i["days"]] == [
        ("29", 2300, 2400, "complete"), ("30", 2300, 2400, "complete"), ("01", 2300, 2400, "complete"),
        ("02", 2300, 2400, "complete"), ("03", 2300, 2400, "complete"), ("04", 2300, 2400, "complete"),
        ("05", None, 2469, "missing")]  # 0.0343 kcal/step x 2000 steps
    assert i["average"] == {"eaten_kcal": 2300, "target_kcal": 2400, "days": 6}
    assert i["adherence"] == {"result": "not_judged", "deviation_pct": -4.2, "tolerance_pct": None,
                              "days_logged": 6, "days": 7}
    assert i["balance"] == {"kcal": None, "days": 0, "kg": None}
    assert all(d["balance_kcal"] is None for d in i["days"])
    assert i["macros"]["protein"]["eaten_g"] == 157  # (2 x 150 + 4 x 160) / 6
    assert i["macros"]["protein"]["target_g"] is not None
    assert i["macros"]["fiber"] == {"eaten_g": 30, "target_g": None, "target_max_g": None}


async def test_intake_before_any_targets_has_no_targets(db, api, clock):
    put(api, "2026-12-07", food=food(2000))
    await sync(db, api, clock.now())

    i = week(db, {}, clock.now())["intake"]

    assert i["days"][-1]["target_kcal"] is None
    assert i["average"] == {"eaten_kcal": 2000, "target_kcal": None, "days": 1}
    assert i["adherence"]["deviation_pct"] is None
    assert i["macros"]["protein"] == {"eaten_g": 150, "target_g": None}


# --- training ------------------------------------------------------------------------------


async def test_training_is_the_sessions_done_the_weeks_prs_and_steps(setup, api, clock):
    api.sessions = [session("a", "2026-11-25", exercise("Bench Press", (75, 5))),
                    session("b", "2026-12-01", exercise("Bench Press", (80, 5))),
                    session("c", "2026-12-04", exercise("Bench Press", (77.5, 5)))]
    for n, steps in ((29, 12_000), (30, 8_000), (1, 10_000)):
        put(api, f"2026-{11 if n > 7 else 12}-{n:02d}", steps=steps)
    await resync(setup, api, clock.now())

    t = week(setup, {"day": "2026-12-05"}, clock.now())["training"]

    assert t["sessions"] == {"done": 2, "planned": None, "skipped": None}
    assert t["lifts"] == {"progressing": None, "counted": None, "stalls": None, "deload_signal": None,
                          "prs": [{"exercise_id": "bench-press", "name": "Bench Press", "date": "2026-12-01",
                                   "e1rm_kg": 93.3}]}
    s = t["steps"]
    assert (s["goal"], s["average"], s["days_at_goal"]) == (10_000, 10_000, 2)
    assert [(d["date"][-2:], d["tracked"], d["steps"]) for d in s["days"][:4]] == [
        ("29", True, 12_000), ("30", True, 8_000), ("01", True, 10_000), ("02", False, None)]


# --- notes ---------------------------------------------------------------------------------


async def test_notes_are_the_weeks_measurements_and_activities(setup, clock):
    setup.execute("INSERT INTO measurements (date, kind, value, created_at) VALUES ('2026-12-01', 'waist_cm', 87, 't')")
    setup.execute("INSERT INTO measurements (date, kind, value, created_at) VALUES ('2026-11-20', 'waist_cm', 88, 't')")
    setup.execute("INSERT INTO activities (date, name, kcal, created_at) VALUES ('2026-12-03', 'Wrestling', 500, 't')")

    n = week(setup, {"day": "2026-12-05"}, clock.now())["notes"]

    assert n == {"context_notes": [], "flags": None, "deferred": [], "due_next_week": [],
                 "measurements": [{"date": "2026-12-01", "kind": "waist_cm", "value": 87.0, "source": "user"}],
                 "activities": [{"date": "2026-12-03", "name": "Wrestling", "kcal": 500.0}]}


# --- the weekly message --------------------------------------------------------------------


async def test_the_weekly_message_is_the_reply_the_weekly_run_sent(db, api, model, settings, clock):
    db.execute("INSERT INTO profile (key, value, updated_at) VALUES ('daily_time', '18:00', 't')")  # same tick
    outbox = FakeOutbox()
    coach = Coach(db, api, build_agent(model, db, settings, [], clock=clock.now), settings, outbox)
    model.script(RuntimeError("down"))  # a first try fails: not sent
    await coach.tick(at(6, 18, 0))
    model.script(tool_use("read_numbers", say="Looking at the week."), text("Week: -0.5 kg, on track."),
                 text("Evening: good day."))
    await coach.tick(at(6, 18, 20))  # the retry, then the daily message
    sent = outbox.texts()
    assert sent.index("Week: -0.5 kg, on track.") < sent.index("Evening: good day.")

    w = week(db, {"day": "2026-12-03"}, at(7, 9))

    assert w["message"] == {"text": "Week: -0.5 kg, on track.", "sent_at": "2026-12-06T18:20:00+01:00"}
    assert w["checkin_at"] == "2026-12-06T18:20:00+01:00"
    assert week(db, {"day": "2026-11-26"}, at(7, 9))["message"] is None  # no run after that week
    assert week(db, {"day": "2026-12-07"}, at(7, 9))["message"] is None  # in progress


async def test_a_weekly_run_that_sent_nothing_has_no_message(setup, clock):
    ran_weekly(setup)

    assert week(setup, {"day": "2026-12-03"}, clock.now())["message"] is None


# --- proposals -----------------------------------------------------------------------------


async def test_a_weeks_proposals_run_to_its_checkin_with_their_outcome(setup, clock):
    calc = {"inputs": {"trend_change_kg": -0.5}, "script": "print(2350)", "result": 2350}
    p1 = proposals.create(setup, at(1, 10), "Base 2,300 kcal.", {"targets": {"base_kcal": 2300}})
    proposals.decline(setup, at(1, 11), p1)
    p2 = proposals.create(setup, at(6, 18), "Base 2,350 kcal.", {"targets": {"base_kcal": 2350}}, calc)
    ran_weekly(setup)  # p2 came from the weekly run

    before = week(setup, {"day": "2026-12-03"}, clock.now())["proposals"]
    now = week(setup, {"day": "2026-12-07"}, clock.now())["proposals"]

    assert [(p["id"], p["status"]) for p in before] == [(p1, "declined"), (p2, "open")]
    assert before[0] == {"id": p1, "text": "Base 2,300 kcal.", "status": "declined",
                         "created_at": "2026-12-01T10:00:00+01:00", "decided_at": "2026-12-01T11:00:00+01:00",
                         "calculation": None}
    assert before[1]["calculation"] == calc
    assert [p["id"] for p in now] == [p2]  # still open: shown on the week in progress too

    p3 = proposals.create(setup, at(7, 8), "Base 2,325 kcal.", {"targets": {"base_kcal": 2325}})

    assert [(p["id"], p["status"]) for p in week(setup, {"day": "2026-12-07"}, clock.now())["proposals"]] == [
        (p3, "open")]
    assert week(setup, {"day": "2026-12-03"}, clock.now())["proposals"][1]["status"] == "superseded"


async def test_proposals_without_a_run_end_at_the_checkin_time(setup, clock):
    p = proposals.create(setup, at(6, 17), "Before the check-in.", {"targets": {"base_kcal": 2350}})

    assert [x["id"] for x in week(setup, {"day": "2026-12-03"}, clock.now())["proposals"]] == [p]


# --- v1's contract -------------------------------------------------------------------------


@pytest.mark.skipif(not SCHEMAS.exists(), reason="v1's schemas are gone")
async def test_the_number_blocks_keep_v1s_keys(setup, clock):
    w = week(setup, {"day": "2026-12-03"}, clock.now())
    for key in ("weight", "intake", "training", "notes"):
        schema = json.loads((SCHEMAS / f"web_week_{key}.schema.json").read_text())
        assert set(schema["required"]) <= set(w[key]), key
    for key in ("decision", "so_far", "reviews", "report", "state", "note"):
        assert key not in w
