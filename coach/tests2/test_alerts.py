"""Alerts by code: stale or failing syncs, a silent health export, a failing
model. Each open alert goes out at most once a day, plus one resolved line."""

import datetime
import sqlite3

import pytest

from fa_coach2 import alerts
from fa_coach2.sync import sync


@pytest.fixture
def steps_db(tmp_path):
    """The api's step db with one sample; `steps_db.newest(t)` adds a sample ending at t."""
    path = tmp_path / "health" / "steps.db"
    path.parent.mkdir()
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE steps (start TEXT, end TEXT, source TEXT, qty REAL, PRIMARY KEY (start, end, source))")
    con.commit()
    con.close()

    class Steps:
        def __init__(self):
            self.path = path

        def newest(self, t: datetime.datetime) -> None:
            utc = t.astimezone(datetime.timezone.utc)
            with sqlite3.connect(path) as c:
                c.execute("INSERT INTO steps VALUES (?, ?, 'iPhone', 100)",
                          ((utc - datetime.timedelta(minutes=1)).isoformat(), utc.isoformat()))
            c.close()

    return Steps()


@pytest.fixture
def check(db, settings, steps_db, clock):
    def run() -> list[str]:
        alerts.check(db, clock.now(), settings, steps_db=steps_db.path)
        return alerts.due_messages(db, clock.now())
    steps_db.newest(clock.now())
    return run


def keys(db):
    return [a["key"] for a in alerts.open_alerts(db)]


async def test_nothing_to_say_when_everything_is_fresh(db, api, clock, check):
    assert check() == []  # no sync attempted yet: no sync alerts either
    await sync(db, api, clock.now())
    assert check() == []
    assert alerts.open_alerts(db) == []


async def test_no_sync_for_36_hours_alerts_once_a_day_and_recovers_once(db, api, clock, check, steps_db):
    await sync(db, api, clock.now())  # Mon 7 Dec 09:00
    clock.advance(hours=35)
    steps_db.newest(clock.now())
    assert check() == []

    clock.advance(hours=2)  # 37 h without a sync
    steps_db.newest(clock.now())
    assert check() == ["Alert: MFP hasn't synced since Mon 7 Dec 09:00.",
                       "Alert: Hevy hasn't synced since Mon 7 Dec 09:00."]
    clock.advance(hours=1)
    assert check() == []  # already sent today
    clock.advance(hours=23)
    steps_db.newest(clock.now())
    assert check() == ["Alert: MFP hasn't synced since Mon 7 Dec 09:00.",
                       "Alert: Hevy hasn't synced since Mon 7 Dec 09:00."]

    await sync(db, api, clock.advance(minutes=5))
    assert check() == ["Resolved: MFP hasn't synced since Mon 7 Dec 09:00.",
                       "Resolved: Hevy hasn't synced since Mon 7 Dec 09:00."]
    assert check() == []
    assert alerts.open_alerts(db) == []


async def test_a_failing_sync_alerts_after_2_hours_and_says_since_when(db, api, clock, check, steps_db):
    await sync(db, api, clock.now())
    api.fail = {"mfp_days"}
    await sync(db, api, clock.advance(hours=1))
    assert check() == []  # a one-off error the next sync may fix: quiet

    await sync(db, api, clock.advance(hours=2))
    assert check() == ["Alert: MFP sync failing: the sync failed (RuntimeError). Last good sync: Mon 7 Dec 09:00."]

    await sync(db, api, clock.advance(hours=40))  # still failing: one alert, not a stale one on top
    steps_db.newest(clock.now())
    assert keys(db) == ["sync:mfp"]
    assert check() == ["Alert: MFP sync failing: the sync failed (RuntimeError). Last good sync: Mon 7 Dec 09:00."]

    api.fail = set()
    await sync(db, api, clock.advance(hours=1))
    assert check() == ["Resolved: MFP sync failing: the sync failed (RuntimeError). Last good sync: Mon 7 Dec 09:00."]


async def test_a_first_sync_that_fails_alerts(db, api, clock, check):
    api.fail = {"hevy_sessions"}
    await sync(db, api, clock.now())

    assert check() == ["Alert: Hevy sync failing: the sync failed (RuntimeError). Last good sync: never."]


async def test_a_silent_health_export_alerts(db, api, clock, check, steps_db):
    await sync(db, api, clock.now())
    for _ in range(3):  # syncs keep working, but no new step samples arrive
        await sync(db, api, clock.advance(hours=13))

    assert check() == ["Alert: No steps from the Apple Health export since Mon 7 Dec 09:00."]

    steps_db.newest(clock.advance(minutes=30))
    assert check() == ["Resolved: No steps from the Apple Health export since Mon 7 Dec 09:00."]


def test_no_step_db_at_all_alerts(db, settings, clock, tmp_path):
    alerts.check(db, clock.now(), settings, steps_db=tmp_path / "missing" / "steps.db")

    assert alerts.due_messages(db, clock.now()) == ["Alert: No steps from the Apple Health export at all."]


def test_the_model_alert_needs_no_model(db, clock, model):
    alerts.open(db, "model", "The model is failing (AuthenticationError).", clock.now())
    alerts.open(db, "model", "The model is failing (AuthenticationError).", clock.advance(minutes=10))

    assert alerts.due_messages(db, clock.now()) == ["Alert: The model is failing (AuthenticationError)."]
    assert alerts.open_alerts(db) == [{"key": "model", "text": "The model is failing (AuthenticationError).",
                                       "opened_at": "2026-12-07T09:00:00+01:00"}]

    alerts.resolve(db, "model", clock.advance(hours=3))
    assert alerts.due_messages(db, clock.now()) == ["Resolved: The model is failing (AuthenticationError)."]
    assert alerts.due_messages(db, clock.now()) == []
    assert model.requests == []


def test_a_flapping_problem_is_still_sent_once_a_day(db, clock):
    alerts.open(db, "model", "The model is failing (RateLimitError).", clock.now())
    assert len(alerts.due_messages(db, clock.now())) == 1
    alerts.resolve(db, "model", clock.advance(hours=1))
    alerts.open(db, "model", "The model is failing (RateLimitError).", clock.advance(hours=1))

    assert alerts.due_messages(db, clock.now()) == ["Resolved: The model is failing (RateLimitError)."]
    alerts.resolve(db, "model", clock.advance(hours=1))  # resolved before it was ever sent: no resolved line
    assert alerts.due_messages(db, clock.now()) == []

    alerts.open(db, "model", "The model is failing (RateLimitError).", clock.advance(hours=20))
    assert alerts.due_messages(db, clock.now()) == []  # 23 h since the last one
    assert alerts.due_messages(db, clock.advance(hours=1)) == ["Alert: The model is failing (RateLimitError)."]


def test_open_alerts_keep_the_newest_text(db, clock):
    alerts.open(db, "sync:mfp", "first", clock.now())
    alerts.open(db, "sync:mfp", "second", clock.advance(hours=1))

    assert alerts.open_alerts(db) == [{"key": "sync:mfp", "text": "second", "opened_at": "2026-12-07T09:00:00+01:00"}]
