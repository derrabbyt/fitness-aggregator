import sqlite3

import pytest

from fa_coach2.config import Settings
from fa_coach2.db import MIGRATIONS, Database

TABLES = {"mfp_days", "mfp_exercises", "weigh_ins", "lift_sessions", "lift_exercises", "lift_sets", "sync_state",
          "profile", "notes", "training_plan", "phases", "targets", "activities", "measurements", "photos",
          "messages", "summary", "proposals", "changes", "alerts", "schedule_runs"}


def tables(db: Database) -> set[str]:
    return {r[0] for r in db.all("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")}


def test_schema_applies_once(db_path):
    db = Database(db_path)
    assert tables(db) == TABLES | {"migrations"}
    assert db.value("SELECT count(*) FROM migrations") == len(list(MIGRATIONS.glob("*.sql")))
    db.execute("INSERT INTO notes (text, created_at, updated_at) VALUES ('x', 't', 't')")
    db.close()
    again = Database(db_path)  # a restart applies nothing twice and keeps the data
    assert again.value("SELECT count(*) FROM notes") == 1


def test_in_memory():
    assert tables(Database()) >= TABLES


def test_one_running_phase_and_one_open_alert_per_key(db):
    db.execute("INSERT INTO phases (kind, start_date, created_at) VALUES ('cut', '2026-11-01', 't')")
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        db.execute("INSERT INTO phases (kind, start_date, created_at) VALUES ('bulk', '2026-12-01', 't')")
    db.execute("INSERT INTO alerts (key, text, opened_at, resolved_at) VALUES ('model', 'down', 't', 't2')")
    db.execute("INSERT INTO alerts (key, text, opened_at) VALUES ('model', 'down again', 't3')")
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        db.execute("INSERT INTO alerts (key, text, opened_at) VALUES ('model', 'twice open', 't4')")


def test_targets_defaults(db):
    db.execute("INSERT INTO targets (valid_from, base_kcal, protein_g_per_kg, fat_g_per_kg, created_at)"
               " VALUES ('2026-12-01', 2300, 2.0, 0.8, 't')")
    row = db.one("SELECT * FROM targets")
    assert (row["step_goal"], row["lifting_kcal"], row["kcal_per_step_at_70kg"]) == (10000, 250, 0.03)


def test_settings_from_env():
    s = Settings.from_env({"COACH_TELEGRAM_BOT_TOKEN": "t", "TELEGRAM_ALLOWED_USER_ID": "7"})
    assert (s.model, s.history_tokens, s.daily_time.isoformat(), s.weekly) == \
        ("claude-opus-5-5", 60000, "20:30:00", "sun 18:00")
    assert s.db_path.name == "coach2.db" and s.db_path.parent.name == "coach"
    s = Settings.from_env({"COACH_TELEGRAM_BOT_TOKEN": "t", "TELEGRAM_ALLOWED_USER_ID": "7",
                           "COACH_MODEL": "claude-sonnet-5-6", "COACH_HISTORY_TOKENS": "30000",
                           "COACH_DAILY_TIME": "21:00", "COACH_WEEKLY": "sat 10:00"})
    assert (s.model, s.history_tokens, s.daily_time.isoformat(), s.weekly) == \
        ("claude-sonnet-5-6", 30000, "21:00:00", "sat 10:00")
