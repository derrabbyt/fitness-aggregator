import datetime
import json
import sqlite3

import pytest

from fa_coach.db import Database as V1Database
from fa_coach2.db import Database
from fa_coach2 import migrate_v1
from fa_coach2.migrate_v1 import migrate_from_v1
from tests2.fakes import TZ

NOW = datetime.datetime(2026, 12, 29, 12, 0, tzinfo=TZ)
T = "2026-11-10T10:00:00+01:00"
PLAN = {"days": {
    "monday": [{"time": "06:30", "name": "Pull", "type": "lift", "optional": False, "id": "mon-1"},
               {"time": None, "name": "Easy run", "type": "run", "optional": True, "id": "mon-2"}],
    "tuesday": [{"time": "evening", "name": "Workout run", "type": "run", "optional": False, "id": "tue-1"}],
    "saturday": [{"time": "midday", "name": "Legs", "type": "lift", "optional": True, "id": "sat-1"}]},
    "exercise_lists": {"Pull": [{"text": "Rows", "names": ["Rows"], "optional": False}]}}


@pytest.fixture
def v1_path(tmp_path):
    """A v1 coach.db built by the old package's migrations, with a few rows of each kind."""
    path = tmp_path / "coach.db"
    db = V1Database(path)
    x = db.execute
    x("INSERT INTO mfp_days VALUES ('2026-12-01', 2300, 150, 250, 60, 30, NULL, 1, 9, 8000, ?, 1200)", (T,))
    x("INSERT INTO mfp_days VALUES ('2026-12-02', NULL, NULL, NULL, NULL, NULL, NULL, 0, 0, NULL, ?, 0)", (T,))
    x("INSERT INTO mfp_exercises VALUES ('2026-12-01', 0, 'Running', 'strava', 1, 400, 5.0, 30, NULL)")
    x("INSERT INTO weigh_ins VALUES ('2026-12-01', 67.4, 0, ?)", (T,))
    x("INSERT INTO lift_sessions VALUES ('h1', '2026-12-01', 'Pull', NULL, NULL, 60, ?, ?)", (T, T))
    x("INSERT INTO lift_exercises VALUES ('h1', 0, 'E1', 'Row', 'weight_reps')")
    x("INSERT INTO lift_sets VALUES ('h1', 0, 0, 'normal', 60, 8, NULL, NULL, NULL)")
    x("INSERT INTO sync_state (source, last_success_at, synced_through, full_read_on)"
      " VALUES ('mfp', ?, '2026-12-02', NULL), ('hevy', ?, '2026-12-02', '2026-12-01')", (T, T))
    x("INSERT INTO profile VALUES ('height_cm', '180', ?)", (T,))
    for i, (text, start, end) in enumerate([("knee hurts", "2026-11-25", None), ("knee hurts", "2026-11-25", "2026-11-25"),
                                            ("skipped wrestling", "2026-11-27", "2026-11-27"),
                                            ("scale reads light", "2026-12-18", "2027-01-10")]):
        x("INSERT INTO context_notes VALUES (?, ?, ?, ?, ?, '[]', NULL, 'no', NULL)", (f"n{i}", T, text, start, end))
    x("INSERT INTO training_plan (valid_from, source, plan, created_at) VALUES ('0001-01-01', 'seed', ?, ?)",
      (json.dumps({"days": {"monday": [{"time": None, "name": "Old", "type": "lift", "optional": False}]}}), T))
    x("INSERT INTO training_plan (valid_from, source, plan, created_at) VALUES ('2026-12-11', 'chat', ?, ?)",
      (json.dumps(PLAN), T))
    cut = {"phase_id": "cut", "start_date": "2026-11-13", "cut_level": "moderate", "deficit_kcal": 750,
           "fat_g_per_kg_start": 0.6, "lifting_kcal_per_session": 200, "run_kcal_discount": 0.75}
    rev = {"phase_id": "reverse_bulk", "start_date": "2026-11-30", "fat_g_per_kg_start": 0.8,
           "lifting_kcal_per_session": 200, "week1_increase_kcal": 300, "starting_calories_kcal": 2019}
    for sid in ("s1", "s2", "s3"):
        x("INSERT INTO phase_setups (id, phase_id, status, created_at, updated_at) VALUES (?, 'cut', 'confirmed', ?, ?)",
          (sid, T, T))
    x("INSERT INTO phases (id, phase_id, setup_id, status, start_date, setup, started_at, ended_at, end_date)"
      " VALUES ('p1', 'cut', 's1', 'ended', '2026-11-13', ?, ?, ?, '2026-11-28')", (json.dumps(cut), T, T))
    x("INSERT INTO phases (id, phase_id, setup_id, status, start_date, setup, started_at, ended_at, end_date)"
      " VALUES ('p0', 'maintenance', 's3', 'ended', '2026-11-30', '{}', ?, ?, '2026-11-29')", (T, T))  # erased
    x("INSERT INTO phases (id, phase_id, setup_id, status, start_date, setup, started_at)"
      " VALUES ('p2', 'reverse_bulk', 's2', 'active', '2026-11-30', ?, ?)", (json.dumps(rev), T))
    # A later setup change (v1's step goal) applies to the targets rows from its date on.
    x("INSERT INTO setup_changes (phase_row_id, key, value, valid_from, source, created_at)"
      " VALUES ('p2', 'step_goal', '8000', '2026-12-06', 'setup_value', ?)", (T,))
    goal = json.dumps({"kcal": 2000, "protein_g": 130, "carbs_g": 250, "fat_g": 54})
    for phase, valid_from, base, surplus, k, avg in [
        ("p1", "2026-11-13", 1924, -750, None, None),
        ("p2", "2026-11-30", 2281, -181, 0.0288, 6500),
        ("p2", "2026-12-01", 2281, -81, 0.0288, 6500),
        ("p2", "2026-12-01", 2100, 100, 0.0288, 6500),  # same day: the later row wins
        ("p2", "2026-12-06", 2070, 100, 0.03, 7000),
    ]:
        x("INSERT INTO targets (phase_row_id, valid_from, source, base_maintenance_kcal, surplus_kcal,"
          " avg_activity_kcal, maintenance_estimate_kcal, avg_daily_target_kcal, mfp_goal, created_at,"
          " step_kcal_per_step, avg_day_steps) VALUES (?, ?, 'x', ?, ?, 200, 2300, 2300, ?, ?, ?, ?)",
          (phase, valid_from, base, surplus, goal, T, k, avg))
    x("INSERT INTO session_statuses (id, date, status, type, name, kcal, created_at)"
      " VALUES ('a1', '2026-12-04', 'extra', 'other', 'Bouldering', 350, ?),"
      " ('a2', '2026-11-27', 'skipped', 'wrestling', 'Wrestling', NULL, ?)", (T, T))
    x("INSERT INTO waist_measurements (date, cm, created_at) VALUES ('2026-12-29', 77, ?)", (T,))
    x("INSERT INTO body_fat_estimates (date, pct, source, created_at) VALUES ('2026-11-30', 14.5, 'model', ?),"
      " ('2026-12-10', 14.0, 'user', ?)", (T, T))
    x("INSERT INTO photos (set_date, path, received_at) VALUES ('2026-11-30', 'photos/2026-11-30/1.jpg', ?)", (T,))
    db.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    db.conn.close()
    return path


def dump(path) -> list[str]:
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        return list(conn.iterdump())
    finally:
        conn.close()


def rows(db: Database, sql: str) -> list[tuple]:
    return [tuple(r) for r in db.all(sql)]


def test_copies_what_stays(v1_path, tmp_path):
    before = dump(v1_path)
    counts = migrate_from_v1(v1_path, tmp_path / "coach2.db", now=NOW)
    assert dump(v1_path) == before  # the old db is never written
    assert counts == {"mfp_days": 2, "mfp_exercises": 1, "weigh_ins": 1, "lift_sessions": 1, "lift_exercises": 1,
                      "lift_sets": 1, "sync_state": 2, "profile": 1, "notes": 3 + len(migrate_v1.DATA_NOTES), "training_plan": 1, "phases": 2,
                      "targets": 4, "activities": 1, "measurements": 3, "photos": 1}
    db = Database(tmp_path / "coach2.db")
    assert rows(db, "SELECT date, kcal, steps, run_steps_removed FROM mfp_days ORDER BY date") == \
        [("2026-12-01", 2300, 8000, 1200), ("2026-12-02", None, None, 0)]
    assert rows(db, "SELECT session_id, weight_kg, reps FROM lift_sets") == [("h1", 60, 8)]
    assert rows(db, "SELECT source, synced_through FROM sync_state ORDER BY source") == \
        [("hevy", "2026-12-02"), ("mfp", "2026-12-02")]
    assert rows(db, "SELECT text FROM notes ORDER BY id") == [
        ("from 2026-11-25: knee hurts",), ("2026-11-27: skipped wrestling",),
        ("2026-12-18 to 2027-01-10: scale reads light",), *((t,) for t in migrate_v1.DATA_NOTES)]
    assert db.value("SELECT text FROM training_plan") == (
        "Mon: Pull 06:30; Easy run (optional)\nTue: Workout run (evening)\nWed: rest\nThu: rest\nFri: rest\n"
        "Sat: Legs (midday, optional)\nSun: rest")
    assert rows(db, "SELECT kind, start_date, end_date FROM phases ORDER BY id") == \
        [("cut", "2026-11-13", "2026-11-28"), ("reverse_bulk", "2026-11-30", None)]
    assert "750" in db.value("SELECT note FROM phases WHERE kind = 'cut'")
    # base_kcal = v1 base at its average steps - k x (avg - step goal) + surplus
    assert rows(db, "SELECT valid_from, base_kcal, protein_g_per_kg, fat_g_per_kg, step_goal, lifting_kcal"
                    " FROM targets ORDER BY valid_from") == [
        ("2026-11-13", 1174, 2.5, 0.6, 10000, 200),
        ("2026-11-30", round(2281 + 0.0288 * 3500 - 181), 2.0, 0.8, 10000, 200),
        ("2026-12-01", round(2100 + 0.0288 * 3500 + 100), 2.0, 0.8, 10000, 200),
        ("2026-12-06", round(2070 - 0.03 * (7000 - 8000) + 100), 2.0, 0.8, 8000, 200)]
    assert rows(db, "SELECT date, name, kcal FROM activities") == [("2026-12-04", "Bouldering", 350)]
    assert rows(db, "SELECT date, kind, value, source FROM measurements ORDER BY date") == [
        ("2026-11-30", "body_fat_pct", 14.5, "estimate"), ("2026-12-10", "body_fat_pct", 14.0, "user"),
        ("2026-12-29", "waist_cm", 77, "user")]
    assert rows(db, "SELECT date, path FROM photos") == [("2026-11-30", "photos/2026-11-30/1.jpg")]
    assert rows(db, "SELECT what, source FROM changes") == [("migration", "migration")]
    assert db.value("SELECT count(*) FROM proposals") == 0 and db.value("SELECT count(*) FROM messages") == 0


def test_runs_once(v1_path, tmp_path):
    new = tmp_path / "coach2.db"
    migrate_from_v1(v1_path, new, now=NOW)
    first = dump(new)
    assert migrate_from_v1(v1_path, new, now=NOW) == {}
    assert dump(new) == first


def test_v1_without_health_steps_rereads_mfp(v1_path, tmp_path):
    conn = sqlite3.connect(v1_path)
    conn.execute("ALTER TABLE mfp_days DROP COLUMN run_steps_removed")
    conn.commit()
    conn.close()
    migrate_from_v1(v1_path, tmp_path / "coach2.db", now=NOW)
    db = Database(tmp_path / "coach2.db")
    assert rows(db, "SELECT source, synced_through FROM sync_state ORDER BY source") == \
        [("hevy", "2026-12-02"), ("mfp", None)]
    assert db.value("SELECT sum(run_steps_removed) FROM mfp_days") == 0


def test_first_start_migrates_from_a_backup_copy_once(v1_path, tmp_path):
    from fa_coach2 import main
    from fa_coach2.config import Settings

    state = tmp_path / "state" / "coach"
    state.mkdir(parents=True)
    (state / "coach.db").write_bytes(v1_path.read_bytes())
    before = dump(state / "coach.db")
    settings = Settings(telegram_token="x", allowed_user_id=1, state_dir=state)

    main.first_start(settings)
    assert settings.db_path.exists() and (state / "coach-v1-backup.db").exists()
    assert dump(state / "coach.db") == before  # v1's db untouched: the fallback
    notes = Database(settings.db_path).value("SELECT count(*) FROM notes")

    main.first_start(settings)  # a v2 db exists: nothing happens
    assert Database(settings.db_path).value("SELECT count(*) FROM notes") == notes
