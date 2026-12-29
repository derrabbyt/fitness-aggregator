"""Shared read-model helpers: the check-in week follows the coach's setting."""

import datetime

from fa_coach2 import data


def test_the_check_in_week_follows_the_profile_setting(db):
    d = datetime.date(2026, 12, 9)  # a Wednesday
    assert data.check_in_week_start(d, db=db) == datetime.date(2026, 12, 6)  # default: Sunday

    db.execute("INSERT INTO profile (key, value, updated_at) VALUES ('weekly_checkin', 'monday 09:00', '2026-12-01')")
    assert data.check_in_week_start(d, db=db) == datetime.date(2026, 12, 7)
