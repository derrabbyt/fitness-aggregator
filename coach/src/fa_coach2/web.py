"""The web page's HTTP API on :8002 (as v1: Starlette + uvicorn, inside the
coach process, reached through fa-api's `/api/coach/*` pass-through; no
login, access control is the tailnet).

    GET  /api/coach/<view>?day=...          VIEWS[view](db, query, now)
    POST /api/coach/refresh/<view>?day=...  sync, then the view
    POST /api/coach/<command>  {json}       COMMANDS[command](db, body, now)
    GET  /api/coach/photos/<date>/<n>       progress photo n (1-based) of that day, JPEG

Errors are `{"error": "<plain reason>"}` with the status of `data.WebError`
(404 for an unknown view or command, 500 for anything unexpected). Views
only read; refresh and commands run through `run` (the caller's lock, so they
never overlap a scheduled run). A command may be async.

Adding a page = adding its functions to VIEWS / COMMANDS below.
"""

import contextlib
import datetime
import inspect
import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from . import views_home, views_setup, views_week
from .data import WebError
from .db import Database

try:  # ticket 10 (Training page); routed only once it exists
    from . import views_training
except ImportError:
    views_training = None

logger = logging.getLogger("fa-coach2.web")
PREFIX = "/api/coach/"

View = Callable[[Database, dict[str, str], datetime.datetime], dict[str, Any]]
Command = Callable[[Database, dict[str, Any], datetime.datetime], Any]

VIEWS: dict[str, View] = {
    "home": views_home.home,
    "home/weight": views_home.weight_detail,
    "home/steps": views_home.steps_detail,
    "home/food": views_home.food_detail,
    "setup": views_setup.setup,
    "week": views_week.week,
}
if views_training is not None:
    VIEWS["training"] = views_training.training
    VIEWS["lift"] = views_training.lift

# POST /api/coach/<name> with a JSON object body. A command with an `api`
# parameter also gets Web.api (the fitness-api client; Setup's MFP goal write).
COMMANDS: dict[str, Command] = {
    **views_setup.COMMANDS,
}


async def _direct(call: Callable[[], Awaitable[Any]]) -> Any:
    return await call()


@dataclass
class Web:
    """What the handlers need. `refresh(now)` syncs (e.g. `sync.sync(db, api, now)`);
    `run` runs a refresh or command under the caller's lock; `api` (the
    fitness-api client, None in tests) goes to commands that take it."""

    db: Database
    state_dir: Path
    refresh: Callable[[datetime.datetime], Awaitable[None]]
    now: Callable[[], datetime.datetime] = lambda: datetime.datetime.now().astimezone()
    run: Callable[[Callable[[], Awaitable[Any]]], Awaitable[Any]] = field(default=_direct)
    api: Any = None

    async def handle(self, method: str, path: str, query: dict[str, str] | None = None,
                     body: bytes = b"") -> Response:
        """One request: the response for `method` on `path` (with or without /api/coach/)."""
        query = dict(query or {})
        name = path.removeprefix(PREFIX).strip("/")
        try:
            if method == "GET" and name.startswith("photos/"):
                return self._photo(name.removeprefix("photos/"))
            if method == "GET":
                return JSONResponse(self._view(name, query))
            if method == "POST" and name.startswith("refresh/"):
                view = name.removeprefix("refresh/")
                self._find(VIEWS, view, "view")
                # Not under `run` (the coach's lock): a Refresh needn't wait for a running
                # background sync or chat turn; its fast sync is overwritten by the next full one.
                return JSONResponse(await self._refresh(view, query))
            if method == "POST":
                fn = self._find(COMMANDS, name, "command")
                payload = _json_object(body)
                extra = {"api": self.api} if "api" in inspect.signature(fn).parameters else {}
                return JSONResponse(await self.run(lambda: _maybe_await(fn(self.db, payload, self.now(), **extra))))
            raise WebError(405, f"{method} isn't served here.")
        except WebError as exc:
            return JSONResponse({"error": exc.message}, status_code=exc.status)
        except Exception as exc:  # noqa: BLE001
            logger.exception("web request failed")
            return JSONResponse({"error": f"That failed ({type(exc).__name__}). Details are in the coach's log."},
                                status_code=500)

    def _view(self, name: str, query: dict[str, str]) -> dict[str, Any]:
        return self._find(VIEWS, name, "view")(self.db, query, self.now())

    async def _refresh(self, name: str, query: dict[str, str]) -> dict[str, Any]:
        await self.refresh(self.now())
        return self._view(name, query)

    @staticmethod
    def _find(table: dict[str, Any], name: str, kind: str) -> Any:
        if name not in table:
            raise WebError(404, f"There is no {kind} {name!r}.")
        return table[name]

    def _photo(self, rest: str) -> Response:
        """Photo n (1-based, in the order received) of a day. Private: no shared
        caching, and neither bytes nor paths are logged."""
        day, _, number = rest.partition("/")
        if not number.isdigit() or int(number) < 1:
            raise WebError(404, "There is no such photo.")
        row = self.db.one("SELECT path FROM photos WHERE date = ? ORDER BY id LIMIT 1 OFFSET ?",
                          (day, int(number) - 1))
        file = (self.state_dir / row["path"]).resolve() if row else None
        if file is None or not file.is_relative_to(self.state_dir.resolve()) or not file.is_file():
            raise WebError(404, "There is no such photo.")
        return Response(file.read_bytes(), media_type="image/jpeg",
                        headers={"Cache-Control": "private, max-age=86400", "X-Content-Type-Options": "nosniff"})


def _json_object(body: bytes) -> dict[str, Any]:
    try:
        value = json.loads(body) if body else {}
    except ValueError:
        raise WebError(400, "The body isn't JSON.") from None
    if not isinstance(value, dict):
        raise WebError(400, "The body must be a JSON object.")
    return value


async def _maybe_await(value: Any) -> Any:
    return await value if inspect.isawaitable(value) else value


def build_app(web: Web) -> Starlette:
    async def endpoint(request: Request) -> Response:
        return await web.handle(request.method, request.url.path, dict(request.query_params), await request.body())

    return Starlette(routes=[Route(PREFIX + "{name:path}", endpoint, methods=["GET", "POST"])])


class _Server(uvicorn.Server):
    """Leaves signals to the Telegram application, which owns the process."""

    def capture_signals(self):  # type: ignore[override]
        return contextlib.nullcontext()


async def serve(web: Web, host: str, port: int) -> None:
    config = uvicorn.Config(build_app(web), host=host, port=port, log_level="warning", access_log=False)
    logger.info("fa-coach2 web API on %s:%s", host, port)
    await _Server(config).serve()
