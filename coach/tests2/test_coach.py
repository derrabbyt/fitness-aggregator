"""The coach core without Telegram: messages, voice, photos, buttons, and the
scheduler step (daily and weekly slots, alerts)."""

import asyncio
import base64
import datetime
import sqlite3

import anthropic
import httpx
import pytest

from fa_coach2 import alerts
from fa_coach2.coach import Coach, parse_weekly
from fa_coach2.config import Settings
from fa_coach2.db import Database
from fa_coach2.main import build_agent
from tests2.fakes import TZ, FakeOutbox, FakeTranscriber, food, text

FAILURE = anthropic.APIConnectionError(request=httpx.Request("POST", "https://api.anthropic.com/v1/messages"))


@pytest.fixture
def settings(tmp_path) -> Settings:
    """State in tmp/coach, with a step db next to it whose newest sample never goes stale."""
    steps = tmp_path / "health" / "steps.db"
    steps.parent.mkdir()
    with sqlite3.connect(steps) as con:
        con.execute("CREATE TABLE steps (start TEXT, end TEXT, source TEXT, qty REAL)")
        con.execute("INSERT INTO steps VALUES ('2099-01-01T00:00:00+00:00', '2099-01-01T00:01:00+00:00', 'x', 1)")
    con.close()
    return Settings(telegram_token="x", allowed_user_id=1, state_dir=tmp_path / "coach")


@pytest.fixture
def outbox() -> FakeOutbox:
    return FakeOutbox()


@pytest.fixture
def make(db, api, model, settings, outbox, clock):
    """`make()` builds a Coach like main does; `make(db=Database(path))` is a restart."""
    def build(db=db, transcriber=None) -> Coach:
        agent = build_agent(model, db, settings, [], clock=clock.now)
        return Coach(db, api, agent, settings, outbox, transcriber=transcriber)
    return build


def at(day: int, hour: int, minute: int = 0) -> datetime.datetime:
    return datetime.datetime(2026, 12, day, hour, minute, tzinfo=TZ)  # Dec 7 2026 is a Monday


def last_user_texts(model) -> list[str]:
    content = model.requests[-1]["messages"][-1]["content"]
    return [b["text"] for b in content if b["type"] == "text"]


async def test_text_syncs_then_goes_through_the_agent_to_the_outbox(make, model, api, outbox, clock):
    model.script(text("Hi! 1,800 kcal so far."))
    await make().on_text("how's today?", clock.now())
    assert api.calls[0][0] == "mfp_days"  # synced before the model saw the message
    assert last_user_texts(model)[-1] == "how's today?"
    assert outbox.texts() == ["Hi! 1,800 kcal so far."]


async def test_daily_message_fires_once_per_slot_also_after_a_restart(make, model, outbox, db_path):
    coach = make()
    await coach.tick(at(7, 20, 29))
    assert model.requests == []  # not before its time

    model.script(text("Good day: 2,350 of 2,400 kcal."))
    await coach.tick(at(7, 20, 30))
    assert "daily evening message" in last_user_texts(model)[-1]
    assert outbox.texts() == ["Good day: 2,350 of 2,400 kcal."]
    await coach.tick(at(7, 20, 45))

    restarted = make(db=Database(db_path))
    await restarted.tick(at(7, 21, 0))
    assert len(model.requests) == 1

    model.script(text("Tuesday done."))
    await restarted.tick(at(8, 20, 31))
    assert len(model.requests) == 2
    assert outbox.texts()[-1] == "Tuesday done."


async def test_scheduled_run_is_stored_as_scheduled(make, model, db):
    model.script(text("Evening."))
    await make().tick(at(7, 20, 30))
    assert [r["kind"] for r in db.all("SELECT kind FROM messages")] == ["scheduled", "scheduled"]


async def test_a_slot_missed_by_hours_is_skipped(make, model):
    await make().tick(at(8, 1, 0))  # 4.5 h after Monday's slot
    assert model.requests == []


async def test_weekly_check_in_on_its_weekday_only(make, model, outbox):
    coach = make()
    await coach.tick(at(12, 18, 5))  # Saturday
    assert model.requests == []
    model.script(text("Week: -0.3 kg, on track."))
    await coach.tick(at(13, 18, 0))  # Sunday
    assert "weekly check-in" in last_user_texts(model)[-1]
    await coach.tick(at(13, 18, 30))
    assert len(model.requests) == 1
    assert outbox.texts() == ["Week: -0.3 kg, on track."]


async def test_profile_overrides_the_times(make, model, db):
    db.execute("INSERT INTO profile (key, value, updated_at) VALUES ('daily_time', '07:15', 'x'),"
               " ('weekly_checkin', 'monday 09:00', 'x')")
    coach = make()
    model.script(text("Morning."), text("Week."))
    await coach.tick(at(7, 7, 14))
    assert model.requests == []
    await coach.tick(at(7, 7, 15))
    assert "daily evening message" in last_user_texts(model)[-1]
    await coach.tick(at(7, 9, 0))
    assert "weekly check-in" in last_user_texts(model)[-1]
    await coach.tick(at(7, 20, 31))  # the settings' daily time no longer counts
    assert len(model.requests) == 2


def test_bad_profile_time_falls_back_to_the_setting(make, db, settings):
    db.execute("INSERT INTO profile (key, value, updated_at) VALUES ('daily_time', 'evening', 'x')")
    assert make().daily_time() == settings.daily_time
    assert parse_weekly("Sun 18:00") == (6, datetime.time(18, 0))


async def test_failed_scheduled_run_is_retried_later(make, model, outbox):
    coach = make()
    model.script(FAILURE)
    await coach.tick(at(7, 20, 30))
    await coach.tick(at(7, 20, 35))
    assert len(model.requests) == 1  # waits before retrying
    model.script(text("Evening."))
    await coach.tick(at(7, 20, 46))
    assert len(model.requests) == 2
    assert [t.split(":")[0] for t in outbox.texts()] == ["Alert", "Evening.", "Resolved"]


async def test_daily_prompt_names_open_data_problems(make, model, api):
    api.fail = {"hevy_sessions"}
    model.script(text("Evening."))
    coach = make()
    await coach.tick(at(7, 20, 0))  # the failing sync opens the alert
    await coach.tick(at(7, 20, 30))
    assert any("Hevy sync failing" in t for t in last_user_texts(model))


async def test_alerts_go_out_once_on_tick(make, api, outbox):
    api.fail = {"mfp_days"}
    coach = make()
    await coach.tick(at(7, 9, 0))
    await coach.tick(at(7, 9, 31))
    await coach.tick(at(7, 12, 0))
    alerts_sent = [t for t in outbox.texts() if t.startswith("Alert:")]
    assert len(alerts_sent) == 1 and "MFP sync failing" in alerts_sent[0]


async def test_model_failure_apologises_and_alerts_until_it_works_again(make, model, outbox, db, clock):
    coach = make()
    model.script(FAILURE)
    await coach.on_text("hi", clock.now())
    assert "can't reach the model" in outbox.texts()[-1]
    assert [a["key"] for a in alerts.open_alerts(db)] == ["model"]

    await coach.tick(clock.advance(minutes=1))
    assert outbox.texts()[-1] == "Alert: The model isn't answering: APIConnectionError. The coach can't reply " \
                                 "until it does; check the proxy login or the API key (COACH_ANTHROPIC_*)."

    model.script(text("Back."))
    await coach.on_text("hello?", clock.advance(minutes=10))
    await coach.tick(clock.advance(minutes=1))
    assert outbox.texts()[-2:] == ["Back.", "Resolved: " + outbox.texts()[-3][len("Alert: "):]]


async def test_voice_note_is_transcribed_and_handled_as_text(make, model, outbox, clock, tmp_path):
    voice = tmp_path / "voice.ogg"
    voice.write_bytes(b"ogg")
    transcriber = FakeTranscriber("I walked twelve thousand steps")
    model.script(text("Nice walk."))
    await make(transcriber=transcriber).on_voice(voice, clock.now())
    assert transcriber.paths == [voice]
    assert last_user_texts(model)[-1] == "[voice note, transcribed] I walked twelve thousand steps"
    assert outbox.texts() == ["Nice walk."]


async def test_empty_or_failed_transcription_never_reaches_the_model(make, model, outbox, clock, tmp_path):
    await make(transcriber=FakeTranscriber("  ")).on_voice(tmp_path / "v", clock.now())
    await make(transcriber=FakeTranscriber(fail=RuntimeError("ffmpeg"))).on_voice(tmp_path / "v", clock.now())
    assert model.requests == []
    assert "couldn't make out" in outbox.texts()[0] and "RuntimeError" in outbox.texts()[1]


async def test_photo_is_stored_and_shown_to_the_model(make, model, outbox, db, settings, clock):
    coach = make()
    model.script(text("Looking lean."), text("Second one."))
    await coach.on_photo(b"\xff\xd8jpeg1", "front, fasted", clock.now())
    await coach.on_photo(b"\xff\xd8jpeg2", None, clock.advance(minutes=1))

    rows = [dict(r) for r in db.all("SELECT date, path, caption FROM photos ORDER BY id")]
    assert rows == [{"date": "2026-12-07", "path": "photos/2026-12-07/1.jpg", "caption": "front, fasted"},
                    {"date": "2026-12-07", "path": "photos/2026-12-07/2.jpg", "caption": None}]
    assert (settings.state_dir / "photos/2026-12-07/1.jpg").read_bytes() == b"\xff\xd8jpeg1"

    first = model.requests[0]["messages"][-1]["content"]
    image = next(b for b in first if b["type"] == "image")
    assert base64.b64decode(image["source"]["data"]) == b"\xff\xd8jpeg1"
    assert image["source"]["media_type"] == "image/jpeg"
    assert first[-1]["text"] == "[photo, saved as photos/2026-12-07/1.jpg] front, fasted"
    assert outbox.texts() == ["Looking lean.", "Second one."]


async def test_button_goes_to_its_handler_by_prefix(make, outbox, clock):
    coach = make()
    taps = []

    async def apply(rest, now):
        taps.append(rest)
        return f"Applied proposal {rest}."

    coach.buttons["apply"] = apply
    await coach.on_button("apply:12", clock.now())
    await coach.on_button("unknown:1", clock.now())
    assert taps == ["12"]
    assert outbox.texts() == ["Applied proposal 12."]


async def test_telegram_outbox_splits_long_replies_and_puts_buttons_on_the_last_part():
    from fa_coach2.telegram import LIMIT, Outbox

    class Bot:
        def __init__(self):
            self.sent = []

        async def send_message(self, chat_id, text, reply_markup=None, parse_mode=None):
            self.sent.append((chat_id, text, reply_markup))

    outbox = Outbox(chat_id=1)
    outbox.bot = Bot()
    await outbox("line\n" * (LIMIT // 3), buttons=[("✅ Apply", "apply:3")])
    assert len(outbox.bot.sent) == 2 and all(len(t) <= LIMIT for _, t, _ in outbox.bot.sent)
    assert outbox.bot.sent[0][2] is None
    assert outbox.bot.sent[1][2].inline_keyboard[0][0].callback_data == "apply:3"


async def test_the_web_api_runs_its_refresh_under_the_coachs_lock(db, api, clock, model, settings):
    from fa_coach2 import main

    coach = main.Coach(db, api, None, settings, FakeOutbox())
    site = main.build_web(coach, settings)
    await coach.lock.acquire()
    task = asyncio.create_task(site.run(lambda: asyncio.sleep(0, "done")))
    await asyncio.sleep(0.01)
    assert not task.done()  # waits for the lock
    coach.lock.release()
    assert await task == "done"


async def test_a_switched_off_daily_message_stays_quiet_until_switched_on(make, model, outbox, db):
    coach = make()
    db.execute("INSERT INTO profile (key, value, updated_at) VALUES ('daily_message', 'off', 't')")
    await coach.tick(at(8, 20, 30))  # Tuesday 20:30: the daily slot, switched off
    await coach.tick(at(8, 20, 31))
    assert model.requests == [] and outbox.texts() == []

    db.execute("UPDATE profile SET value = 'on' WHERE key = 'daily_message'")
    model.script(text("Back on."))
    await coach.tick(at(8, 20, 40))  # still within the slot: it goes now
    assert outbox.texts() == ["Back on."]


async def test_telegram_gets_html_and_plain_text_when_it_refuses_the_html():
    from fa_coach2.telegram import Outbox

    class Bot:
        def __init__(self):
            self.sent = []

        async def send_message(self, chat_id, text, reply_markup=None, parse_mode=None):
            if parse_mode == "HTML" and "refuse" in text:
                raise RuntimeError("Bad Request: can't parse entities")
            self.sent.append((text, parse_mode))

    outbox = Outbox(chat_id=1)
    outbox.bot = Bot()
    await outbox("## Today\n**2,400** kcal")
    await outbox("**refuse** this")
    assert outbox.bot.sent == [("<b>Today</b>\n<b>2,400</b> kcal", "HTML"), ("**refuse** this", None)]


async def test_refresh_is_fast_then_a_full_sync_corrects_in_the_background(make, api, db, settings):
    from fa_coach2 import main

    coach = make()
    clock_day = "2026-12-07"
    api.days[clock_day] = {"food": food(2400, complete=True, entries=12)}
    await coach.tick(at(7, 9))  # the scheduler's first (exact) sync
    api.calls.clear()
    site = main.build_web(coach, settings)

    await site.run(lambda: site.refresh(at(7, 12)))
    assert [c[1].get("fast") for c in api.calls if c[0] == "mfp_days"] == [True]
    await asyncio.sleep(0.05)  # the background full sync
    assert [c[1].get("fast") for c in api.calls if c[0] == "mfp_days"] == [True, False]
    assert db.value("SELECT food_entries FROM mfp_days WHERE date = ?", (clock_day,)) == 12
