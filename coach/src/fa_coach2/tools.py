"""The agent's tools (everything but propose/approve, ticket 06).

- `query` / `python`: read the coach db and the api's step db (`health`).
  `python` runs on snapshot copies of both dbs, so a script can't change them.
- MFP and Hevy: every tool the api's MCP servers list, prefixed `mfp__` /
  `hevy__`, except `fitness_set_goal` (goal changes go through proposals).
  A write is sent once; an identical write (same tool, same args) within
  `DUPLICATE_WINDOW` is refused.
- Stored values: notes, training plan, profile, reported activities,
  measurements; and `day_target` for a date.

    tools = await build_tools(db, api, settings)
"""

import asyncio
import datetime
import json
import logging
import os
import re
import sqlite3
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from . import targets
from .agent import Tool
from .config import Settings
from .db import Database

logger = logging.getLogger("fa-coach2")

MCP_SERVERS = ("mfp", "hevy")
HIDDEN = {"fitness_set_goal"}  # only through an approved proposal (mfp_goal.py)
READ_NAME = re.compile(r"^(fitness|hevy)_(get|list|search)_")
DUPLICATE_WINDOW = datetime.timedelta(minutes=10)
MAX_ROWS = 200
QUERY_SECONDS = 20
PYTHON_TIMEOUT = 60
OUTPUT_CHARS = 16_000

HELPER = '''"""Read-only access to snapshot copies of the coach db and the step db."""
import os, sqlite3
import pandas as pd

def connect():
    """The coach db (read-only) with the api's step db attached as `health`."""
    con = sqlite3.connect(f"file:{os.environ['COACH_DB']}?mode=ro", uri=True)
    if os.path.exists(os.environ["STEPS_DB"]):
        con.execute("ATTACH DATABASE ? AS health", (f"file:{os.environ['STEPS_DB']}?mode=ro",))
    return con

def df(sql, *params):
    """A query's result as a pandas DataFrame."""
    with connect() as con:
        return pd.read_sql_query(sql, con, params=params)
'''


def _schema(**props: Any) -> dict[str, Any]:
    """An object schema; every property is required unless its spec says "optional": True."""
    required = [k for k, v in props.items() if not v.pop("optional", False)]
    return {"type": "object", "properties": props, "required": required}


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)


def is_write(item: dict[str, Any]) -> bool:
    """A listed MCP tool is a read if its annotations say readOnlyHint, or its
    name is <fitness|hevy>_<get|list|search>_...; anything else is a write."""
    if (item.get("annotations") or {}).get("readOnlyHint") is True:
        return False
    return not READ_NAME.match(item["name"])


async def build_tools(db: Database, api: Any, settings: Settings, steps_db: Path | None = None) -> list[Tool]:
    """All tools. A server whose listing fails is left out (logged)."""
    steps_db = steps_db or settings.state_dir.parent / "health" / "steps.db"
    tools = _data_tools(db, steps_db) + _store_tools(db)
    for server in MCP_SERVERS:
        try:
            listed = await api.list_tools(server)
        except Exception as exc:  # noqa: BLE001 - the coach runs without them
            logger.warning("listing the api's %s tools failed: %s", server, exc)
            continue
        tools += [_mcp_tool(api, server, item) for item in listed if item["name"] not in HIDDEN]
    return tools


# --- query and python ---------------------------------------------------------------


def _db_file(db: Database) -> Path:
    return Path(db.value("SELECT file FROM pragma_database_list WHERE name = 'main'"))


def _data_tools(db: Database, steps_db: Path) -> list[Tool]:
    async def query(args: dict[str, Any], now: datetime.datetime) -> str:
        return await asyncio.to_thread(run_query, _db_file(db), steps_db, args["sql"])

    async def python(args: dict[str, Any], now: datetime.datetime) -> str:
        return await run_python(_db_file(db), steps_db, args["code"])

    return [
        Tool("query", "Read-only SQLite on the coach db; the api's step db is attached as `health` "
             "(e.g. health.steps). Returns at most 200 rows as `|`-separated text; aggregate in SQL.",
             _schema(sql={"type": "string"}), query),
        Tool("python", "Run a Python 3 script (pandas, numpy) for estimates and ad-hoc analysis; returns "
             "stdout+stderr (print what you need). `from data import connect, df`: connect() gives a "
             "read-only sqlite3 connection to the coach db with the step db as `health`; df(sql, *params) "
             "a DataFrame. The dbs are snapshot copies: nothing can be written. 60 s timeout.",
             _schema(code={"type": "string"}), python),
    ]


def run_query(db_file: Path, steps_db: Path, sql: str) -> str:
    """Rows of `sql` on read-only connections, as compact text."""
    con = sqlite3.connect(f"file:{db_file}?mode=ro", uri=True)
    try:
        con.execute("PRAGMA query_only = ON")
        if steps_db.exists():
            con.execute("ATTACH DATABASE ? AS health", (f"file:{steps_db}?mode=ro",))
        deadline = time.monotonic() + QUERY_SECONDS
        con.set_progress_handler(lambda: int(time.monotonic() > deadline), 10_000)
        cur = con.execute(sql)
        if cur.description is None:
            return "ok (no rows)"
        rows = cur.fetchmany(MAX_ROWS + 1)
        lines = ["|".join(d[0] for d in cur.description)]
        lines += ["|".join("" if v is None else str(v) for v in row) for row in rows[:MAX_ROWS]]
        more = f"\n[more than {MAX_ROWS} rows; only the first {MAX_ROWS} shown]" if len(rows) > MAX_ROWS else ""
        return "\n".join(lines) + f"\n({min(len(rows), MAX_ROWS)} rows){more}"
    except sqlite3.OperationalError as exc:
        if str(exc) == "interrupted":
            raise RuntimeError(f"query stopped after {QUERY_SECONDS} s") from exc
        raise
    finally:
        con.close()


def _snapshot(src: Path, dst: Path) -> None:
    """A consistent copy of `src` at `dst`, made read-only."""
    source = sqlite3.connect(f"file:{src}?mode=ro", uri=True)
    target = sqlite3.connect(dst)
    try:
        source.backup(target)
    finally:
        source.close()
        target.close()
    dst.chmod(0o444)


async def run_python(db_file: Path, steps_db: Path, code: str) -> str:
    """Run `code` in a subprocess in a temp dir with snapshot copies of the dbs."""
    with tempfile.TemporaryDirectory(prefix="coach-py-") as tmp:
        work = Path(tmp)
        coach_copy, steps_copy = work / "coach.db", work / "steps.db"
        await asyncio.to_thread(_snapshot, db_file, coach_copy)
        if steps_db.exists():
            await asyncio.to_thread(_snapshot, steps_db, steps_copy)
        (work / "data.py").write_text(HELPER, encoding="utf-8")
        (work / "script.py").write_text(code, encoding="utf-8")
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": tmp, "MPLCONFIGDIR": tmp,
               "COACH_DB": str(coach_copy), "STEPS_DB": str(steps_copy), "PYTHONDONTWRITEBYTECODE": "1"}
        proc = await asyncio.create_subprocess_exec(
            sys.executable, "script.py", cwd=tmp, env=env,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), PYTHON_TIMEOUT)
        except TimeoutError:
            proc.kill()
            await proc.wait()
            return f"killed after {PYTHON_TIMEOUT} s"
    text = out.decode("utf-8", "replace")
    if len(text) > OUTPUT_CHARS:
        text = text[:OUTPUT_CHARS] + f"\n[output cut to {OUTPUT_CHARS} of {len(text)} characters]"
    return f"exit {proc.returncode}\n{text}" if proc.returncode else (text or "(no output)")


# --- MFP and Hevy -------------------------------------------------------------------


def _mcp_tool(api: Any, server: str, item: dict[str, Any]) -> Tool:
    name, write = item["name"], is_write(item)
    sent: dict[str, datetime.datetime] = {}  # this tool's writes: args JSON -> when

    async def call(args: dict[str, Any], now: datetime.datetime) -> str:
        if write:
            key = json.dumps(args, sort_keys=True, default=str)
            last = sent.get(key)
            if last is not None and now - last < DUPLICATE_WINDOW:
                return (f"refused: the identical {name} call was already sent at {last:%H:%M}. "
                        "Read the data back to check it landed; never send a write twice.")
            sent[key] = now
        return _json(await api.call_tool(server, name, args))

    source = "MyFitnessPal" if server == "mfp" else "Hevy"
    note = (f"{source} WRITE: sent once, never retried; on doubt read back instead of resending. "
            if write else f"{source} read. ")
    schema = item.get("inputSchema") or {"type": "object", "properties": {}}
    return Tool(f"{server}__{name}", note + (item.get("description") or "").strip(), schema, call)


# --- stored values ------------------------------------------------------------------


def _store_tools(db: Database) -> list[Tool]:
    def at(now: datetime.datetime) -> str:
        return now.isoformat(timespec="seconds")

    def log(now: datetime.datetime, what: str, before: Any, after: Any, why: str | None) -> None:
        db.execute("INSERT INTO changes (at, what, before, after, why, source) VALUES (?, ?, ?, ?, ?, 'coach')",
                   (at(now), what, None if before is None else _json(before),
                    None if after is None else _json(after), why))

    def note_text(note_id: int) -> str:
        row = db.one("SELECT text FROM notes WHERE id = ?", (note_id,))
        if row is None:
            raise ValueError(f"no note {note_id}")
        return row["text"]

    async def note_add(args, now):
        with db.transaction():
            nid = db.execute("INSERT INTO notes (text, created_at, updated_at) VALUES (?, ?, ?)",
                             (args["text"], at(now), at(now))).lastrowid
            log(now, "note", None, {"id": nid, "text": args["text"]}, None)
        return f"note {nid} added"

    async def note_edit(args, now):
        nid = args["id"]
        with db.transaction():
            old = note_text(nid)
            db.execute("UPDATE notes SET text = ?, updated_at = ? WHERE id = ?", (args["text"], at(now), nid))
            log(now, "note", {"id": nid, "text": old}, {"id": nid, "text": args["text"]}, None)
        return f"note {nid} changed"

    async def note_delete(args, now):
        nid = args["id"]
        with db.transaction():
            old = note_text(nid)
            db.execute("DELETE FROM notes WHERE id = ?", (nid,))
            log(now, "note", {"id": nid, "text": old}, None, None)
        return f"note {nid} deleted"

    async def training_plan_set(args, now):
        with db.transaction():
            old = db.value("SELECT text FROM training_plan ORDER BY id DESC LIMIT 1")
            db.execute("INSERT INTO training_plan (text, created_at) VALUES (?, ?)", (args["text"], at(now)))
            log(now, "training_plan", old, args["text"], args.get("why"))
        return "training plan saved"

    async def activity_log(args, now):
        day = datetime.date.fromisoformat(args["date"]).isoformat()
        with db.transaction():
            aid = db.execute("INSERT INTO activities (date, name, kcal, created_at) VALUES (?, ?, ?, ?)",
                             (day, args["name"], float(args["kcal"]), at(now))).lastrowid
            log(now, "activity", None, {"id": aid, "date": day, "name": args["name"], "kcal": args["kcal"]},
                args.get("why"))
        target = targets.day_target(db, day)
        total = f"; {day}'s target is now {target['total_kcal']} kcal" if target else ""
        return f"activity {aid} logged{total}"

    async def profile_set(args, now):
        key, value = args["key"], args.get("value")
        remove = value is None or value == ""
        with db.transaction():
            old = db.value("SELECT value FROM profile WHERE key = ?", (key,))
            if remove:
                db.execute("DELETE FROM profile WHERE key = ?", (key,))
            else:
                db.execute("INSERT INTO profile (key, value, updated_at) VALUES (?, ?, ?) ON CONFLICT (key) "
                           "DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
                           (key, str(value), at(now)))
            log(now, f"profile.{key}", old, None if remove else str(value), None)
        return f"profile {key} {'removed' if remove else 'set'}"

    async def measurement_add(args, now):
        day = datetime.date.fromisoformat(args["date"]).isoformat()
        mid = db.execute("INSERT INTO measurements (date, kind, value, source, created_at) VALUES (?, ?, ?, ?, ?)",
                         (day, args["kind"], float(args["value"]), args.get("source") or "user", at(now))).lastrowid
        return f"measurement {mid} saved"

    async def day_target(args, now):
        result = targets.day_target(db, args.get("date") or now.date().isoformat())
        return _json(result) if result else "no targets set for that day"

    date = {"type": "string", "description": "YYYY-MM-DD"}
    why = {"type": "string", "description": "why, in a few words", "optional": True}
    return [
        Tool("note_add", "Add one of the user's lasting notes (only when they ask you to remember something).",
             _schema(text={"type": "string"}), note_add),
        Tool("note_edit", "Replace the text of a note (ids are in the prompt).",
             _schema(id={"type": "integer"}, text={"type": "string"}), note_edit),
        Tool("note_delete", "Delete a note (when the user asks to forget it).",
             _schema(id={"type": "integer"}), note_delete),
        Tool("training_plan_set", "Replace the training plan (plain text, a rough weekly outline); "
             "send the whole new text.", _schema(text={"type": "string"}, why=dict(why)), training_plan_set),
        Tool("activity_log", "Log an activity outside Hevy and Strava the user reported, with its kcal (known or "
             "your estimate); it adds to that day's target right away.",
             _schema(date=dict(date), name={"type": "string"}, kcal={"type": "number"}, why=dict(why)),
             activity_log),
        Tool("profile_set", "Set a profile fact (key -> value, e.g. height_cm, birth_year); "
             "an empty value removes it.",
             _schema(key={"type": "string"}, value={"type": ["string", "number", "null"]}), profile_set),
        Tool("measurement_add", "Store a waist (cm) or body fat (%) measurement; source 'estimate' for "
             "your own estimate (e.g. from a photo).",
             _schema(date=dict(date), kind={"type": "string", "enum": ["waist_cm", "body_fat_pct"]},
                     value={"type": "number"},
                     source={"type": "string", "enum": ["user", "estimate"], "optional": True}),
             measurement_add),
        Tool("day_target", "A day's calorie target with its parts (base, steps, lifting, runs, activities) "
             "and macros, as JSON. Default today.", _schema(date={**date, "optional": True}), day_target),
    ]
