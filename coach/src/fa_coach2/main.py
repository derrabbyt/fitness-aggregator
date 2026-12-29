"""Entry point `fa-coach2`: settings, db, api, model, tools, agent, coach, Telegram.

Environment: see config.py (COACH_TELEGRAM_BOT_TOKEN, TELEGRAM_ALLOWED_USER_ID,
FA_API_URL, FA_TOOLS_URL, COACH_MODEL, COACH_ANTHROPIC_* else ANTHROPIC_*,
COACH_DAILY_TIME, COACH_WEEKLY, WHISPER_CLI / WHISPER_MODEL, ...)."""

import asyncio
import datetime
import json
import logging
import sqlite3
from collections.abc import Callable
from typing import Any

import anthropic

from . import alerts, migrate_v1, proposals, sync, telegram, web
from .agent import Agent, Tool
from .api_client import HttpApiClient
from .coach import Coach, WhisperTranscriber
from .config import Settings
from .db import Database
from .telegram import now
from .tools import build_tools
from .tools_proposals import build_proposal_tools

logger = logging.getLogger("fa-coach2")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # its INFO lines contain the bot token URL
    settings = Settings.from_env()
    first_start(settings)
    db = Database(settings.db_path)
    api = HttpApiClient(settings.api_url, settings.tools_url)
    outbox = telegram.Outbox(settings.allowed_user_id)
    tools = asyncio.run(load_tools(db, api, settings)) + build_proposal_tools(db, api, outbox)
    agent = build_agent(model_client(settings), db, settings, tools)
    coach = Coach(db, api, agent, settings, outbox,
                  transcriber=WhisperTranscriber(settings.whisper_cli, settings.whisper_model))
    wire_buttons(coach)
    site = build_web(coach, settings)
    background = [lambda: web.serve(site, settings.web_host, settings.web_port)]
    telegram.run(coach, outbox, settings.telegram_token, settings.allowed_user_id, background)


def first_start(settings: Settings) -> None:
    """Without a v2 db yet: migrate v1's coach.db next to it (from a backup
    copy, so its WAL is included and the original is never opened for
    writing). v1's db stays as it is: the fallback."""
    old = settings.state_dir / "coach.db"
    if settings.db_path.exists() or not old.exists():
        return
    copy = settings.state_dir / "coach-v1-backup.db"
    src = sqlite3.connect(f"file:{old}?mode=ro", uri=True)
    dst = sqlite3.connect(copy)
    try:
        src.backup(dst)
    finally:
        src.close()
        dst.close()
    counts = migrate_v1.migrate_from_v1(copy, settings.db_path)
    logger.info("migrated v1's coach.db (backup %s): %s", copy.name, counts)


def build_web(coach: Coach, settings: Settings) -> web.Web:
    """The web page's API: refreshes and commands run under the coach's lock,
    like Telegram messages and the scheduler."""
    async def locked(fn):
        async with coach.lock:
            return await fn()

    return web.Web(coach.db, settings.state_dir, refresh=quick_then_full(coach, locked), now=now, run=locked,
                   api=coach.api)


def quick_then_full(coach: Coach, locked: Callable) -> Callable:
    """The web page's Refresh: a fast sync of today (MFP totals without the
    diary page, MFP and Hevy at once, ~1 s) so the page updates right away,
    then a full sync of the recent week in the background that overwrites it
    with the diary page's exact values. One background sync at a time."""
    background: set[asyncio.Task] = set()

    async def refresh(at: datetime.datetime) -> None:
        await sync.sync(coach.db, coach.api, at, sync.QUICK_RECHECK_DAYS, fast=True)
        if not background:
            task = asyncio.create_task(locked(lambda: sync.sync(coach.db, coach.api, now())))
            background.add(task)
            task.add_done_callback(background.discard)

    return refresh


def build_agent(client: Any, db: Database, settings: Settings, tools: list[Tool],
                clock: Callable[[], datetime.datetime] = now) -> Agent:
    """The agent with the model alert wired: opened when a model call fails, resolved when a turn succeeds."""
    return Agent(client, db, settings, tools,
                 on_model_error=lambda exc: alerts.open(db, "model", model_alert(exc), clock()),
                 on_model_ok=lambda: alerts.resolve(db, "model", clock()))


def model_alert(exc: Exception) -> str:
    status = getattr(exc, "status_code", None)
    name = type(exc).__name__ + (f" {status}" if status else "")
    return (f"The model isn't answering: {name}. The coach can't reply until it does; "
            "check the proxy login or the API key (COACH_ANTHROPIC_*).")


def model_client(settings: Settings) -> Any:
    try:
        return anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key, base_url=settings.anthropic_base_url)
    except anthropic.AnthropicError as exc:  # no key: run anyway, every call fails and alerts
        logger.error("no model client: %s", exc)
        return _NoModel()


async def load_tools(db: Database, api: Any, settings: Settings) -> list[Tool]:
    """The agent's tools from tools.py (the proposal tools are added in main)."""
    return await build_tools(db, api, settings)


def wire_buttons(coach: Coach) -> None:
    """The ✅ Apply button ("apply:<id>"): applies the proposal as it stands and
    stores the outcome as an assistant message, so the model knows."""
    async def apply(rest: str, at: datetime.datetime) -> str:
        try:
            text = await proposals.apply(coach.db, coach.api, at, int(rest), source="user")
        except ValueError as exc:
            text = f"⚠️ {str(exc)[:1].upper()}{str(exc)[1:]}"
        content = [{"type": "text", "text": f"[Apply button tapped] {text}"}]
        coach.db.execute("INSERT INTO messages (at, role, content, kind) VALUES (?, 'assistant', ?, 'chat')",
                         (at.isoformat(timespec="seconds"), json.dumps(content, ensure_ascii=False)))
        return text

    coach.buttons["apply"] = apply


class _NoModel:
    def __init__(self) -> None:
        self.messages = self

    async def create(self, **_: Any) -> Any:
        raise anthropic.AnthropicError("no model client configured (COACH_ANTHROPIC_API_KEY / ANTHROPIC_API_KEY)")


if __name__ == "__main__":
    main()
