import datetime

from fa_coach2.prompt import build_system, data_summary
from tests2.fakes import TZ

NOW = datetime.datetime(2026, 12, 29, 15, 4, tzinfo=TZ)  # a Tuesday


def seed(db):
    db.execute("INSERT INTO profile (key, value, updated_at) VALUES ('height_cm', '180', 't')")
    db.execute("INSERT INTO notes (text, created_at, updated_at) VALUES ('Knee hurts on lunges', 't', 't')")
    db.execute("INSERT INTO training_plan (text, created_at) VALUES ('Mon: Pull\nTue: rest', 't')")
    db.execute("INSERT INTO phases (kind, start_date, goal_rate_kg_week, created_at)"
               " VALUES ('reverse_bulk', '2026-12-14', 0.2, 't')")
    db.execute("INSERT INTO targets (valid_from, base_kcal, protein_g_per_kg, fat_g_per_kg, created_at)"
               " VALUES ('2026-12-14', 2350, 2.0, 0.9, 't')")
    db.execute("INSERT INTO proposals (text, changes, created_at) VALUES ('Base +100', '{\"base_kcal\": 2450}',"
               " '2026-12-27T18:00:00')")
    db.execute("INSERT INTO summary (text, through_message_id, created_at) VALUES ('Agreed to hold.', 0, 't')")
    for day, weight, kcal in [("2026-12-21", 68.0, 2300), ("2026-12-22", 68.4, 2500), ("2026-12-28", 68.6, 2400)]:
        db.execute("INSERT INTO weigh_ins (date, weight_kg, synced_at) VALUES (?, ?, 't')", (day, weight))
        db.execute("INSERT INTO mfp_days (date, kcal, protein_g, carbs_g, fat_g, complete, food_entries, steps,"
                   " synced_at) VALUES (?, ?, 140, 280, 70, 1, 9, 11000, 't')", (day, kcal))
    db.execute("INSERT INTO lift_sessions (id, date, name, first_seen_at, synced_at)"
               " VALUES ('s1', '2026-12-28', 'Pull', 't', 't')")
    db.execute("INSERT INTO mfp_exercises (date, position, name, is_run, kcal, distance_km)"
               " VALUES ('2026-12-28', 0, 'Run', 1, 450, 6.2)")
    db.execute("INSERT INTO activities (date, name, kcal, created_at) VALUES ('2026-12-28', 'Wrestling', 600, 't')")


def test_system_prompt_has_everything(db):
    seed(db)
    guidelines, context = build_system(db, NOW)
    assert "Reverse into bulk" in guidelines["text"]
    for part in ["Today is Tuesday, 2026-12-29.", "height_cm: 180", "[1] Knee hurts on lunges", "Mon: Pull",
                 "reverse_bulk since 2026-12-14 (week 3), goal +0.20 kg/wk", "base 2350 kcal",
                 "[1] 2026-12-27: Base +100", "Agreed to hold."]:
        assert part in context["text"], part
    assert "15:04" not in context["text"]  # the time goes on the message, not the system prompt


def test_empty_db_still_builds(db):
    _, context = build_system(db, NOW)
    assert "Phase: none running" in context["text"] and "(none)" in context["text"]


def test_data_summary(db):
    seed(db)
    summary = data_summary(db, NOW.date())
    lines = summary.splitlines()
    week = next(l for l in lines if l.startswith("- 2026-12-21"))
    assert "weight 68.20 kg" in week and "from 2 weigh-ins" in week and "intake 2400 kcal" in week
    current = next(l for l in lines if l.startswith("- 2026-12-28 (so far)"))
    assert "weight 68.60 kg (+0.40)" in current and "lifts 1" in current and "runs 1" in current
    day = next(l for l in lines if l.startswith("- Mon 2026-12-28"))
    assert "lift Pull" in day and "run 6.2 km 450.0 kcal" in day and "Wrestling 600 kcal" in day
    assert sum(l.startswith("- ") and l[2:5].isalpha() for l in lines) == 7  # the last 7 days
