"""Telegram adapter around the Coach: only the allowed user; text, voice notes,
photos, button taps and /start; a loop calling `coach.tick` every minute.
Replies: the model's Markdown as Telegram HTML (tg_format), split at
Telegram's length limit; plain text if Telegram refuses the HTML."""

import asyncio
import contextlib
import datetime
import logging
import tempfile
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from telegram import BotCommand, InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ChatAction
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes, MessageHandler, filters

from .coach import Coach
from .tg_format import to_html

logger = logging.getLogger("fa-coach2")

TICK_SECONDS = 60
LIMIT = 3500  # Telegram allows 4096 characters; HTML tags and escapes add some
START = "Hi, I'm your coach. Write or talk to me any time; I'll check in every evening and on the weekly check-in."


def now() -> datetime.datetime:
    return datetime.datetime.now().astimezone()


class Outbox:
    """`await outbox(text, buttons=None)` sends to the one user; `bot` is set once the bot is up.
    `buttons`: one row of (label, callback data)."""

    def __init__(self, chat_id: int):
        self.chat_id = chat_id  # private chat: chat id == user id
        self.bot: Any = None

    async def __call__(self, text: str, buttons: list[tuple[str, str]] | None = None) -> None:
        markup = None
        if buttons:
            markup = InlineKeyboardMarkup([[InlineKeyboardButton(label, callback_data=data) for label, data in buttons]])
        chunks = split(text)
        for i, chunk in enumerate(chunks):
            last = markup if i == len(chunks) - 1 else None
            try:
                await self.bot.send_message(self.chat_id, to_html(chunk), parse_mode="HTML", reply_markup=last)
            except Exception:  # HTML refused (or another error): once more as plain text
                logger.warning("HTML send failed; sending as plain text", exc_info=True)
                try:
                    await self.bot.send_message(self.chat_id, chunk, reply_markup=last)
                except Exception:  # a failed send is logged; the coach carries on
                    logger.exception("sending to Telegram failed")


def split(text: str, limit: int = LIMIT) -> list[str]:
    """Chunks of at most `limit` characters, cut at a line break where possible."""
    text = text.strip() or "…"
    chunks = []
    while len(text) > limit:
        cut = text.rfind("\n", 0, limit)
        cut = cut if cut > 0 else limit
        chunks.append(text[:cut])
        text = text[cut:].lstrip("\n")
    chunks.append(text)
    return chunks


class Adapter:
    def __init__(self, coach: Coach, allowed_user_id: int):
        self.coach = coach
        self.allowed = allowed_user_id

    async def on_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        await update.effective_message.reply_text(START)

    async def on_text(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        text = update.effective_message.text
        await self._typing(context.bot, self.coach.on_text(text, now()))

    async def on_voice(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        msg = update.effective_message
        file = await (msg.voice or msg.audio).get_file()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "voice"
            await file.download_to_drive(path)
            await self._typing(context.bot, self.coach.on_voice(path, now()))

    async def on_photo(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        msg = update.effective_message
        file = await msg.photo[-1].get_file()  # the largest size
        data = bytes(await file.download_as_bytearray())
        await self._typing(context.bot, self.coach.on_photo(data, msg.caption, now()))

    async def on_tap(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        query = update.callback_query
        if query is None or query.from_user is None or query.from_user.id != self.allowed or not query.data:
            return
        await query.answer()
        await self.coach.on_button(query.data, now())

    async def _typing(self, bot: Any, call: Awaitable[None]) -> None:
        """Run a coach call with the "typing…" indicator shown until it ends."""
        async def keep_typing() -> None:
            while True:
                with contextlib.suppress(Exception):
                    await bot.send_chat_action(self.allowed, ChatAction.TYPING)
                await asyncio.sleep(4)

        typing = asyncio.create_task(keep_typing())
        try:
            await call
        finally:
            typing.cancel()

    async def ticker(self) -> None:
        while True:
            try:
                await self.coach.tick(now())
            except Exception:
                logger.exception("tick failed")
            await asyncio.sleep(TICK_SECONDS)


def run(coach: Coach, outbox: Outbox, token: str, allowed_user_id: int,
        background: list[Callable[[], Awaitable[None]]] = ()) -> None:
    """Poll Telegram until stopped. `background`: more tasks to run in the
    same event loop (e.g. the web page's HTTP server)."""
    adapter = Adapter(coach, allowed_user_id)
    tasks: list[asyncio.Task] = []

    async def post_init(app: Application) -> None:
        outbox.bot = app.bot
        await app.bot.set_my_commands([BotCommand("start", "Start")])
        tasks.append(asyncio.create_task(adapter.ticker()))
        tasks.extend(asyncio.create_task(start()) for start in background)

    async def post_shutdown(app: Application) -> None:
        for task in tasks:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
        logger.error("telegram error: %r", context.error)

    app = Application.builder().token(token).post_init(post_init).post_shutdown(post_shutdown).build()
    you = filters.User(allowed_user_id)
    app.add_handler(CommandHandler("start", adapter.on_start, filters=you))
    app.add_handler(MessageHandler(you & filters.TEXT, adapter.on_text))
    app.add_handler(MessageHandler(you & (filters.VOICE | filters.AUDIO), adapter.on_voice))
    app.add_handler(MessageHandler(you & filters.PHOTO, adapter.on_photo))
    app.add_handler(CallbackQueryHandler(adapter.on_tap))
    app.add_error_handler(on_error)
    logger.info("fa-coach2 polling")
    app.run_polling(allowed_updates=["message", "callback_query"], drop_pending_updates=False)
