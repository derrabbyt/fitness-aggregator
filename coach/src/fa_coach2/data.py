"""Read-model helpers shared by the web views (and later the agent): dates,
the `?day=` parameter, freshness, the check-in week, weight trend and rate,
the day's food, and lift history (estimated 1RM, PRs, strength trend).

Plain functions over the coach db; nothing here decides anything.
"""

import datetime
import os
from collections.abc import Iterator, Mapping
from typing import Any

from .config import Settings
from .db import Database
from .targets import trend_weight

Date = datetime.date
DAY = datetime.timedelta(days=1)
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
SOURCES = ("mfp", "hevy")
SYNC_MAX_AGE_HOURS = 36  # past this the page says the data is stale (as alerts.STALE_HOURS)
STRENGTH_WINDOW_DAYS = 28
STRENGTH_FLAT_PCT = 1.0  # rate within ±1 %/week is flat
STRENGTH_MIN_SPAN_DAYS = 7


class WebError(Exception):
    """A request the web refuses: `status` is the HTTP status, `message` the plain reason."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


# --- dates ---------------------------------------------------------------------------


def dates(start: Date, end: Date) -> Iterator[Date]:
    """Every day from `start` to `end`, both included."""
    d = start
    while d <= end:
        yield d
        d += DAY


def day(query: Mapping[str, str], now: datetime.datetime) -> Date:
    """`?day=YYYY-MM-DD`, default today. A future day is refused (400)."""
    raw = query.get("day")
    if not raw:
        return now.date()
    try:
        value = Date.fromisoformat(raw)
    except ValueError:
        raise WebError(400, f"{raw!r} is not a date (YYYY-MM-DD).") from None
    if value > now.date():
        raise WebError(400, "That day hasn't started yet.")
    return value


def iso_week(d: Date) -> str:
    year, week, _ = d.isocalendar()
    return f"{year}-W{week:02d}"


def checkin_weekday(db: Database | None = None, weekly: str | None = None) -> int:
    """The weekly check-in's weekday (0 = Monday), as the scheduler reads it:
    the profile's `weekly_checkin` (set through the coach), else the setting
    ("sun 18:00", COACH_WEEKLY); Monday if neither can be read."""
    profile = db.value("SELECT value FROM profile WHERE key = 'weekly_checkin'") if db is not None else None
    for value in (weekly, profile, os.environ.get("COACH_WEEKLY"), Settings.weekly):
        day = (value or "").strip().lower()[:3]
        if day in WEEKDAYS:
            return WEEKDAYS.index(day)
    return 0


def check_in_week_start(d: Date, weekday: int | None = None, db: Database | None = None) -> Date:
    """The first day of the check-in week holding `d`: a week starts on the
    check-in's weekday (the check-in looks back at the 7 days before it)."""
    weekday = checkin_weekday(db) if weekday is None else weekday
    return d - ((d.weekday() - weekday) % 7) * DAY


# --- freshness ---------------------------------------------------------------------------


def freshness(db: Database, now: datetime.datetime, max_age_hours: float = SYNC_MAX_AGE_HOURS) -> dict[str, Any]:
    """{last_sync_at, age_hours, stale}: last_sync_at is the older of MFP's and
    Hevy's last successful syncs (null until both succeeded); stale when it is
    missing or older than `max_age_hours`."""
    rows = {r["source"]: r["last_success_at"] for r in db.all("SELECT source, last_success_at FROM sync_state")}
    successes = [rows.get(s) for s in SOURCES]
    last = None if None in successes else min(successes, key=_time)
    age = None if last is None else round((now - _time(last)).total_seconds() / 3600, 1)
    return {"last_sync_at": last, "age_hours": age, "stale": age is None or age > max_age_hours}


def _time(iso: str) -> datetime.datetime:
    t = datetime.datetime.fromisoformat(iso.replace("Z", "+00:00"))
    return t if t.tzinfo else t.astimezone()


# --- weight --------------------------------------------------------------------------


def weekly_rate(db: Database, d: Date) -> float | None:
    """The trend on `d` minus the trend 7 days earlier (kg per week); None without both."""
    now, before = trend_weight(db, d), trend_weight(db, d - 7 * DAY)
    return round(now - before, 2) if now is not None and before is not None else None


def latest_weigh_in(db: Database, d: Date) -> dict[str, Any] | None:
    """The most recent weigh-in on or before `d` (outliers too, marked)."""
    row = db.one("SELECT date, weight_kg, outlier FROM weigh_ins WHERE date <= ? ORDER BY date DESC LIMIT 1",
                 (d.isoformat(),))
    return {"date": row["date"], "kg": row["weight_kg"], "outlier": bool(row["outlier"])} if row else None


# --- food ----------------------------------------------------------------------------


def eaten(db: Database, d: Date) -> dict[str, Any]:
    """The day's synced food in whole numbers and `logged`: "complete" when
    the day has food, else "missing" (all values None)."""
    row = db.one("SELECT kcal, protein_g, carbs_g, fat_g, fiber_g FROM mfp_days WHERE date = ?", (d.isoformat(),))
    logged = row is not None and row["kcal"] is not None
    out: dict[str, Any] = {k: (round(row[k]) if logged and row[k] is not None else None)
                           for k in ("kcal", "protein_g", "carbs_g", "fat_g", "fiber_g")}
    out["logged"] = "complete" if logged else "missing"
    return out


# --- lifts ---------------------------------------------------------------------------


def lift_history(db: Database, until: Date) -> dict[str, list[dict[str, Any]]]:
    """Per lift (as the Training page names it), oldest first, one entry per
    session up to `until` with a working set: {date, session_id, title,
    e1rm_kg, is_pr}. The best set and its e1RM are the Training page's
    (views_training), so Home and Training agree. A PR beats every earlier
    session of the lift (the first session sets none)."""
    from .views_training import all_lifts

    out: dict[str, list[dict[str, Any]]] = {}
    for lift_id, lift in all_lifts(db).items():
        entries: list[dict[str, Any]] = []
        for s in lift["sessions"]:
            if s["date"] > until.isoformat() or not s["best"]:
                continue
            value = s["best"]["e1rm_kg"]
            is_pr = bool(entries) and value > max(e["e1rm_kg"] for e in entries)
            entries.append({"date": s["date"], "session_id": s["session_id"], "title": lift["name"],
                            "e1rm_kg": value, "is_pr": is_pr})
        if entries:
            out[lift_id] = entries
    return out


def prs_per_session(history: dict[str, list[dict[str, Any]]]) -> dict[str, int]:
    out: dict[str, int] = {}
    for entries in history.values():
        for e in entries:
            if e["is_pr"]:
                out[e["session_id"]] = out.get(e["session_id"], 0) + 1
    return out


def strength_trend(db: Database, d: Date, days: int = 14,
                   history: dict[str, list[dict[str, Any]]] | None = None) -> dict[str, Any]:
    """Whether lifting improves overall, as of `d`: for each of the `days`
    days ending `d`, the mean over lifts trained at least twice in the 28
    days ending that day of their latest e1RM as % of their first there.
    The rate (% per week) is the mean of each lift's change over its own span
    (at least a week) as of `d`; within ±1 % flat, else rising or falling.
    `lifts_trained`: lifts with any session in the window ending `d`."""
    history = lift_history(db, d) if history is None else history
    points, changes = [], []
    for n in range(days - 1, -1, -1):
        end = d - n * DAY
        start = end - (STRENGTH_WINDOW_DAYS - 1) * DAY
        changes = [c for c in (_change(entries, start, end) for entries in history.values()) if c is not None]
        pcts = [pct for pct, _ in changes]
        points.append({"date": end.isoformat(), "pct": round(sum(pcts) / len(pcts), 1) if pcts else None})
    rates = [(pct - 100) / (max(span, STRENGTH_MIN_SPAN_DAYS) / 7) for pct, span in changes]
    rate = round(sum(rates) / len(rates), 1) if rates else None
    first = (d - (STRENGTH_WINDOW_DAYS - 1) * DAY).isoformat()
    trained = sum(1 for entries in history.values() if any(first <= e["date"] <= d.isoformat() for e in entries))
    direction = (None if rate is None else "rising" if rate > STRENGTH_FLAT_PCT
                 else "falling" if rate < -STRENGTH_FLAT_PCT else "flat")
    return {"window_days": STRENGTH_WINDOW_DAYS, "start": points[0]["date"], "end": d.isoformat(),
            "points": points, "rate_pct_per_week": rate, "direction": direction, "lifts": len(rates),
            "lifts_trained": trained}


def _change(entries: list[dict[str, Any]], start: Date, end: Date) -> tuple[float, int] | None:
    """The lift's latest e1RM in start..end as % of its first there and the
    days between them; None with fewer than 2 sessions."""
    window = [e for e in entries if start.isoformat() <= e["date"] <= end.isoformat()]
    if len(window) < 2:
        return None
    span = (Date.fromisoformat(window[-1]["date"]) - Date.fromisoformat(window[0]["date"])).days
    return window[-1]["e1rm_kg"] / window[0]["e1rm_kg"] * 100, span
