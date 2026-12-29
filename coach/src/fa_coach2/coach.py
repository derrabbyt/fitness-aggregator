"""The coach without Telegram: user messages, voice notes, photos and button
taps go to the agent, and `tick` is the scheduler step.

Everything the coach says goes out through `outbox(text, buttons=None)`;
`buttons` is one row of (label, callback data). One call runs at a time.

Schedule (`tick`, every minute):
- a sync at most every SYNC_EVERY;
- the daily message at the daily time and the weekly check-in at the weekly
  slot (settings, overridable by the profile keys `daily_time` "20:30" and
  `weekly_checkin` "sun 18:00"), each once per slot, even across restarts
  (`schedule_runs`). A slot is due from its time until LATE after it; a run
  that failed is retried after RETRY, TRIES times at most;
- alerts.check, then the due alert texts are sent (code only, no model).
"""

import asyncio
import base64
import datetime
import logging
import os
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import anthropic

from . import alerts
from .config import Settings
from .db import Database
from .sync import sync

logger = logging.getLogger("fa-coach2")

SYNC_EVERY = datetime.timedelta(minutes=30)  # from the scheduler
SYNC_FRESH = datetime.timedelta(minutes=2)  # a user message or scheduled job syncs unless one ran this recently
LATE = datetime.timedelta(hours=4)  # a slot missed by more than this (coach down) is skipped
RETRY = datetime.timedelta(minutes=15)  # after a failed scheduled run
TRIES = 3  # runs per slot at most (each failed try leaves its prompt in the history)
PHOTOS_DIR = "photos"
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")

DAILY_PROMPT = (
    "Scheduled job: the daily evening message. How today went against its target (food, steps, "
    "training), anything worth acting on, and a suggestion for tomorrow. Keep it short. If any data "
    "is stale or missing (MFP, Hevy, Apple Health steps), say so in one line.")
WEEKLY_PROMPT = (
    "Scheduled job: the weekly check-in. The week's numbers (weekly averages), the trend against the "
    "phase goal, and a suggestion. Propose changes; apply nothing without the user's approval.")

Outbox = Callable[..., Awaitable[Any]]
ButtonHandler = Callable[[str, datetime.datetime], Awaitable[str | None]]


class Coach:
    def __init__(self, db: Database, api: Any, agent: Any, settings: Settings, outbox: Outbox,
                 transcriber: Any = None):
        self.db = db
        self.api = api
        self.agent = agent
        self.settings = settings
        self.outbox = outbox
        self.transcriber = transcriber  # `await transcribe(path) -> str`
        # Button prefix -> `await handler(rest_of_data, now)`, its text (if any) is sent.
        self.buttons: dict[str, ButtonHandler] = {}
        self.lock = asyncio.Lock()
        self._synced_at: datetime.datetime | None = None
        self._failed: dict[str, tuple[int, datetime.datetime]] = {}  # slot -> (tries, last try)

    # --- the user ------------------------------------------------------------------

    async def on_text(self, text: str, now: datetime.datetime) -> None:
        async with self.lock:
            await self._turn(text, now)

    async def on_voice(self, path: Path | str, now: datetime.datetime) -> None:
        """A voice note: transcribed, then handled as text."""
        async with self.lock:
            try:
                text = (await self.transcriber.transcribe(Path(path))).strip()
            except Exception as exc:
                logger.exception("transcription failed")
                await self.outbox(f"Sorry, I couldn't transcribe that voice note ({type(exc).__name__}).")
                return
            if not text:
                await self.outbox("I couldn't make out anything in that voice note.")
                return
            await self._turn(f"[voice note, transcribed] {text}", now)

    async def on_photo(self, data: bytes, caption: str | None, now: datetime.datetime) -> None:
        """A photo: stored under photos/<date>/<n>.jpg and shown to the model with its caption."""
        async with self.lock:
            rel = self._store_photo(data, caption, now)
            note = f"[photo, saved as {rel}]" + (f" {caption}" if caption else "")
            image = {"type": "image",
                     "source": {"type": "base64", "media_type": "image/jpeg", "data": base64.b64encode(data).decode()}}
            await self._turn([image, {"type": "text", "text": note}], now)

    async def on_button(self, data: str, now: datetime.datetime) -> None:
        """A tap: "prefix:rest" goes to `buttons[prefix](rest, now)`."""
        prefix, _, rest = data.partition(":")
        handler = self.buttons.get(prefix)
        if handler is None:
            logger.warning("tap on unknown button %r", data)
            return
        async with self.lock:
            try:
                reply = await handler(rest, now)
            except Exception as exc:
                logger.exception("button %s failed", data)
                reply = f"Sorry, that failed ({type(exc).__name__})."
            if reply:
                await self.outbox(reply)

    async def _turn(self, content: str | list[dict[str, Any]], now: datetime.datetime) -> None:
        await self._sync(now, SYNC_FRESH)
        try:
            reply = await self.agent.run(content, now)
        except anthropic.AnthropicError as exc:  # the agent has opened the model alert
            await self.outbox(f"Sorry, I can't reach the model right now ({type(exc).__name__}). Try again later.")
            return
        except Exception as exc:
            logger.exception("agent turn failed")
            await self.outbox(f"Sorry, that failed ({type(exc).__name__}). Details are in the coach's log.")
            return
        if reply:
            await self.outbox(reply)

    def _store_photo(self, data: bytes, caption: str | None, now: datetime.datetime) -> str:
        day = now.date().isoformat()
        folder = self.settings.state_dir / PHOTOS_DIR / day
        folder.mkdir(parents=True, exist_ok=True)
        n = 1
        while (folder / f"{n}.jpg").exists():
            n += 1
        (folder / f"{n}.jpg").write_bytes(data)
        rel = f"{PHOTOS_DIR}/{day}/{n}.jpg"
        self.db.execute("INSERT INTO photos (date, path, caption, received_at) VALUES (?, ?, ?, ?)",
                        (day, rel, caption, now.isoformat(timespec="seconds")))
        return rel

    # --- the schedule ----------------------------------------------------------------

    async def tick(self, now: datetime.datetime) -> None:
        """The scheduler step: sync if due, the daily and weekly messages when their slot comes, alerts."""
        async with self.lock:
            await self._sync(now, SYNC_EVERY)
            daily, weekly = self.daily_time(), self.weekly_slot()
            for name, slot, prompt in (("weekly", _weekly_slot(now, *weekly), WEEKLY_PROMPT),
                                       ("daily", _daily_slot(now, daily), self._daily_prompt())):
                if slot is not None and self.message_enabled(name):
                    await self._scheduled(f"{name}:{slot.date().isoformat()}", prompt, now)
            try:
                alerts.check(self.db, now, self.settings)
            except Exception:
                logger.exception("alerts check failed")
            for text in alerts.due_messages(self.db, now):
                await self.outbox(text)

    def message_enabled(self, name: str) -> bool:
        """Whether the "daily" or "weekly" message is on: profile `<name>_message`
        "off" switches it off (the web Setup toggle or the coach); alerts always go."""
        return (self._profile(f"{name}_message") or "on").strip().lower() != "off"

    def daily_time(self) -> datetime.time:
        """The daily message time: profile `daily_time` ("20:30"), else the setting."""
        value = self._profile("daily_time")
        if value:
            try:
                return datetime.time.fromisoformat(value.strip())
            except ValueError:
                logger.warning("profile daily_time %r isn't a time like 20:30; using the setting", value)
        return self.settings.daily_time

    def weekly_slot(self) -> tuple[int, datetime.time]:
        """The weekly check-in (weekday 0 = Monday, time): profile `weekly_checkin` ("sun 18:00"), else the setting."""
        value = self._profile("weekly_checkin")
        if value:
            try:
                return parse_weekly(value)
            except ValueError:
                logger.warning("profile weekly_checkin %r isn't like 'sun 18:00'; using the setting", value)
        return parse_weekly(self.settings.weekly)

    async def _scheduled(self, key: str, prompt: str, now: datetime.datetime) -> None:
        """Run one slot's job unless it already ran (or failed less than RETRY ago)."""
        if self.db.one("SELECT 1 FROM schedule_runs WHERE slot = ?", (key,)):
            return
        tries, last = self._failed.get(key, (0, None))
        if tries >= TRIES or (last is not None and now - last < RETRY):
            return
        await self._sync(now, SYNC_FRESH)
        try:
            reply = await self.agent.run(prompt, now, kind="scheduled")
        except Exception:
            logger.exception("scheduled %s failed (try %d of %d)", key, tries + 1, TRIES)
            self._failed[key] = (tries + 1, now)
            return
        self.db.execute("INSERT OR IGNORE INTO schedule_runs (slot, at) VALUES (?, ?)",
                        (key, now.isoformat(timespec="seconds")))
        self._failed.pop(key, None)
        if reply:
            await self.outbox(reply)

    def _daily_prompt(self) -> str:
        problems = [a["text"] for a in alerts.open_alerts(self.db)]
        if not problems:
            return DAILY_PROMPT
        return DAILY_PROMPT + "\nOpen data problems right now:\n" + "\n".join(f"- {p}" for p in problems)

    async def _sync(self, now: datetime.datetime, max_age: datetime.timedelta) -> None:
        if self._synced_at is not None and now - self._synced_at < max_age:
            return
        self._synced_at = now
        try:
            await sync(self.db, self.api, now)
        except Exception:  # sync records its own errors; this is a last guard
            logger.exception("sync failed")

    def _profile(self, key: str) -> str | None:
        return self.db.value("SELECT value FROM profile WHERE key = ?", (key,))


def parse_weekly(text: str) -> tuple[int, datetime.time]:
    """"sun 18:00" (any weekday name or its first three letters) -> (6, 18:00)."""
    day, _, time = text.strip().lower().partition(" ")
    if day[:3] not in WEEKDAYS:
        raise ValueError(f"unknown weekday in {text!r}")
    return WEEKDAYS.index(day[:3]), datetime.time.fromisoformat(time.strip())


def _daily_slot(now: datetime.datetime, at: datetime.time) -> datetime.datetime | None:
    """The daily slot that is due now (today's or, just after midnight, yesterday's)."""
    for days in (0, 1):
        slot = datetime.datetime.combine(now.date() - datetime.timedelta(days=days), at, now.tzinfo)
        if slot <= now < slot + LATE:
            return slot
    return None


def _weekly_slot(now: datetime.datetime, weekday: int, at: datetime.time) -> datetime.datetime | None:
    slot = _daily_slot(now, at)
    return slot if slot is not None and slot.weekday() == weekday else None


class WhisperTranscriber:
    """Voice notes to text with whisper.cpp (as v1): ffmpeg to 16 kHz mono wav, then whisper-cli."""

    TIMEOUT = 180

    def __init__(self, cli: str, model: str):
        self.cli = cli
        self.model = model

    async def transcribe(self, path: Path) -> str:
        wav = path.with_name(path.name + ".wav")
        try:
            await self._run("ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-i", str(path),
                            "-ar", "16000", "-ac", "1", str(wav))
            out = await self._run(self.cli, "-m", self.model, "-l", "auto", "-nt", "-np",
                                  "-t", str(os.cpu_count() or 4), "-f", str(wav))
        finally:
            wav.unlink(missing_ok=True)
        return " ".join(out.split())

    async def _run(self, *cmd: str) -> str:
        proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE,
                                                    stderr=asyncio.subprocess.PIPE)
        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=self.TIMEOUT)
        except TimeoutError:
            proc.kill()
            await proc.wait()
            raise
        if proc.returncode != 0:
            raise RuntimeError(f"{Path(cmd[0]).name} failed: {stderr.decode(errors='replace').strip()[-300:]}")
        return stdout.decode(errors="replace")
