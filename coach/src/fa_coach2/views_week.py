"""The web page's Week: GET /api/coach/week?day=YYYY-MM-DD, the check-in week
holding the day (it starts on the check-in's weekday, Sun-Sat with Sunday
check-ins; the check-in after it looks back at it).

Without `?day=`, the week holding today, except on the check-in day and the
day after once that check-in ran: then the week it just looked back at, so the
weekly message just sent is what the page opens on (as v1).

- `message`: the weekly message as sent for the week: the final reply of the
  scheduled weekly run after it (`schedule_runs` slot "weekly:<date>", within
  the 7 days after the week). Null while the week runs, or when no run
  succeeded or it sent nothing.
- `proposals`: the proposals made from the check-in that opened the week
  (exclusive) to the one that closed it (inclusive), so those of the weekly
  run belong to the week it looked back at; on the week in progress also
  every open one (where Home's banner leads). Read-only: decided in Telegram.
- Number blocks `weight`, `intake`, `training`, `notes` in v1's JSON shape
  (coach-skills/schemas/web_week_*.schema.json) where the page reads it,
  from v2 data. `source` is "so_far" for the week in progress and "check_in"
  for a finished week. What came from v1 machinery that v2 dropped is null
  (or empty): weight band, vs_band and weigh_ins_needed; intake balance and
  adherence tolerance (result always "not_judged"); lift progressing,
  counted, stalls and deload_signal; planned and skipped sessions; flags;
  context notes, deferred items and measurements due (empty lists). Notes
  adds the week's `measurements` and reported `activities`.

v1's decision, so_far, reviews and skip-reason parts are gone.
"""

import datetime
import json
import os
from typing import Any

from . import data
from .coach import WEEKLY_PROMPT, parse_weekly
from .config import Settings
from .data import DAY, Date
from .db import Database
from .targets import day_target, phase_on, trend_weight
from .views_home import MACROS, day_steps

JUST_SENT_DAYS = 1  # the default week stays on the one just looked back at through the day after its check-in


def week(db: Database, query: dict[str, str], now: datetime.datetime) -> dict[str, Any]:
    today = now.date()
    start = data.check_in_week_start(data.day(query, now), db=db)
    if not query.get("day"):
        run = weekly_run(db, start - DAY)
        if run is not None and (today - run[0]).days <= JUST_SENT_DAYS:
            start -= 7 * DAY
    end = start + 6 * DAY
    last = min(today, end)
    current = start <= today <= end
    first = _first_day(db)
    phase = phase_on(db, last)
    return {
        "iso_week": data.iso_week(end),
        "start": start.isoformat(),
        "end": end.isoformat(),
        "is_current": current,
        "prev_start": (start - 7 * DAY).isoformat() if first is not None and start - DAY >= first else None,
        "next_start": None if end >= today else (start + 7 * DAY).isoformat(),
        "phase_week": (last - Date.fromisoformat(phase["start_date"])).days // 7 + 1 if phase else None,
        "checkin_at": _checkin_moment(db, end, now).isoformat(timespec="seconds"),
        "message": None if current else weekly_message(db, end),
        "proposals": week_proposals(db, start, end, now, current),
        "freshness": data.freshness(db, now),
        "weight": weight(db, start, last, current),
        "intake": intake(db, start, last, current),
        "training": training(db, start, last, current),
        "notes": notes(db, start, end),
    }


def _first_day(db: Database) -> Date | None:
    """The first day with a weigh-in, food, steps or a Hevy session (sync stores empty MFP days too)."""
    value = db.value("SELECT MIN(d) FROM (SELECT MIN(date) AS d FROM weigh_ins UNION ALL SELECT MIN(date)"
                     " FROM mfp_days WHERE kcal IS NOT NULL OR steps IS NOT NULL UNION ALL"
                     " SELECT MIN(date) FROM lift_sessions)")
    return Date.fromisoformat(value) if value else None


def _source(current: bool) -> str:
    return "so_far" if current else "check_in"


# --- the weekly message ----------------------------------------------------------------------


def weekly_run(db: Database, end: Date) -> tuple[Date, str] | None:
    """The successful weekly run after the week ending `end` (the first within
    7 days, so a changed check-in weekday still finds it): (its day, its time)."""
    row = db.one("SELECT slot, at FROM schedule_runs WHERE slot BETWEEN ? AND ? ORDER BY slot LIMIT 1",
                 (f"weekly:{(end + DAY).isoformat()}", f"weekly:{(end + 7 * DAY).isoformat()}"))
    return (Date.fromisoformat(row["slot"].removeprefix("weekly:")), row["at"]) if row else None


def is_weekly_prompt(content: list[dict[str, Any]]) -> bool:
    """A stored user message is the weekly check-in's prompt (coach.WEEKLY_PROMPT)."""
    return any(b.get("type") == "text" and b.get("text") == WEEKLY_PROMPT for b in content)


def weekly_message(db: Database, end: Date) -> dict[str, Any] | None:
    """{text, sent_at} of the weekly message after the week ending `end`: the
    text of the run's last assistant message (what the coach sent). Every
    message of a run is stored with the run's time, which schedule_runs keeps."""
    run = weekly_run(db, end)
    if run is None:
        return None
    rows = db.all("SELECT role, content FROM messages WHERE at = ? AND kind = 'scheduled' ORDER BY id", (run[1],))
    final, inside = None, False
    for row in rows:
        content = json.loads(row["content"])
        if row["role"] == "user" and any(b.get("type") != "tool_result" for b in content):
            if inside:
                break  # the next run of the same tick (the daily message)
            inside = is_weekly_prompt(content)
        elif inside and row["role"] == "assistant":
            final = content
    text = "\n\n".join(b["text"] for b in final or [] if b.get("type") == "text").strip()
    return {"text": text, "sent_at": run[1]} if text else None


# --- proposals -------------------------------------------------------------------------------


def _checkin_time(db: Database) -> datetime.time:
    """The weekly check-in's time, read as the scheduler reads it."""
    profile = db.value("SELECT value FROM profile WHERE key = 'weekly_checkin'")
    for value in (profile, os.environ.get("COACH_WEEKLY"), Settings.weekly):
        try:
            return parse_weekly(value or "")[1]
        except ValueError:
            continue
    return datetime.time(18, 0)


def _checkin_moment(db: Database, end: Date, now: datetime.datetime) -> datetime.datetime:
    """When the check-in after the week ending `end` ran, or is due to run."""
    run = weekly_run(db, end)
    if run is not None:
        return _time(run[1])
    return datetime.datetime.combine(end + DAY, _checkin_time(db), now.tzinfo)


def _time(iso: str) -> datetime.datetime:
    t = datetime.datetime.fromisoformat(iso.replace("Z", "+00:00"))
    return t if t.tzinfo else t.astimezone()


def week_proposals(db: Database, start: Date, end: Date, now: datetime.datetime,
                   current: bool) -> list[dict[str, Any]]:
    opened, closed = _checkin_moment(db, start - DAY, now), _checkin_moment(db, end, now)
    out = []
    for row in db.all("SELECT id, text, status, created_at, decided_at, calculation FROM proposals ORDER BY id"):
        created = _time(row["created_at"])
        if opened < created <= closed or (current and row["status"] == "open"):
            out.append({**dict(row), "calculation": json.loads(row["calculation"]) if row["calculation"] else None})
    return out


# --- weight ----------------------------------------------------------------------------------


def weight(db: Database, start: Date, last: Date, current: bool) -> dict[str, Any]:
    """The trend at the week's last day so far, the rate over the 7 days
    ending it (for a finished week: the week itself) and the chart from the
    day before the week."""
    first = start - DAY
    rows = {r["date"]: r for r in db.all("SELECT date, weight_kg, outlier FROM weigh_ins WHERE date BETWEEN ? AND ?",
                                         (first.isoformat(), last.isoformat()))}
    series = []
    for d in data.dates(first, last):
        row = rows.get(d.isoformat())
        series.append({"date": d.isoformat(), "kg": row["weight_kg"] if row else None,
                       "outlier": bool(row["outlier"]) if row else False, "trend_kg": trend_weight(db, d),
                       "band_low_kg": None, "band_high_kg": None})
    return {
        "source": _source(current),
        "trend_kg": trend_weight(db, last),
        "prev_trend_kg": trend_weight(db, first),
        "weekly_rate_kg": data.weekly_rate(db, last),
        "rate_window": "last_7_days" if current else "week",
        "band": None,
        "vs_band": None,
        "weigh_ins": sum(1 for d, r in rows.items() if d >= start.isoformat() and not r["outlier"]),
        "weigh_ins_needed": None,
        "days": (last - start).days + 1,
        "series": series,
    }


# --- intake ----------------------------------------------------------------------------------


def intake(db: Database, start: Date, last: Date, current: bool) -> dict[str, Any]:
    """Each day eaten against its target, the averages over the logged days,
    the deviation of their total from target, and the macros a day."""
    days, eaten, targets = [], {}, {}
    for d in data.dates(start, last):
        ate, target = data.eaten(db, d), day_target(db, d)
        eaten[d], targets[d] = ate, target
        days.append({"date": d.isoformat(), "eaten_kcal": ate["kcal"],
                     "target_kcal": target["total_kcal"] if target else None, "logged": ate["logged"],
                     "balance_kcal": None})  # no burn estimate in v2
    logged = [d for d in eaten if eaten[d]["logged"] == "complete"]
    with_target = [d for d in logged if targets[d]]
    eaten_total = sum(eaten[d]["kcal"] for d in with_target)
    target_total = sum(targets[d]["total_kcal"] for d in with_target)
    with_macros = [d for d in logged if targets[d] and targets[d]["macros"]] or \
                  [d for d in eaten if targets[d] and targets[d]["macros"]]
    macros: dict[str, Any] = {k: {"eaten_g": _avg(eaten[d][f"{k}_g"] for d in logged),
                                  "target_g": _avg(targets[d]["macros"][f"{k}_g"] for d in with_macros)}
                              for k in MACROS}
    macros["fiber"] = {"eaten_g": _avg(eaten[d]["fiber_g"] for d in logged), "target_g": None, "target_max_g": None}
    return {
        "source": _source(current),
        "days": days,
        "balance": {"kcal": None, "days": 0, "kg": None},
        "average": {"eaten_kcal": _avg(eaten[d]["kcal"] for d in logged),
                    "target_kcal": _avg(targets[d]["total_kcal"] for d in with_target), "days": len(logged)},
        "adherence": {"result": "not_judged",
                      "deviation_pct": round((eaten_total - target_total) / target_total * 100, 1)
                      if target_total else None,
                      "tolerance_pct": None, "days_logged": len(logged), "days": len(days)},
        "macros": macros,
    }


def _avg(values) -> int | None:
    found = [v for v in values if v is not None]
    return round(sum(found) / len(found)) if found else None


# --- training --------------------------------------------------------------------------------


def training(db: Database, start: Date, last: Date, current: bool) -> dict[str, Any]:
    """Hevy sessions done, the PRs set during the week (by estimated 1RM, as
    on Training) and the steps of each day against the goal."""
    first, end = start.isoformat(), last.isoformat()
    prs = [{"exercise_id": lift_id, "name": e["title"], "date": e["date"], "e1rm_kg": e["e1rm_kg"]}
           for lift_id, entries in data.lift_history(db, last).items()
           for e in entries if e["is_pr"] and e["date"] >= first]
    steps = [day_steps(db, d) for d in data.dates(start, last)]
    tracked = [d["steps"] for d in steps if d["tracked"]]
    return {
        "source": _source(current),
        "lifts": {"progressing": None, "counted": None, "stalls": None,
                  "prs": sorted(prs, key=lambda p: (p["date"], p["name"])), "deload_signal": None},
        "sessions": {"done": db.value("SELECT COUNT(*) FROM lift_sessions WHERE date BETWEEN ? AND ?", (first, end)),
                     "planned": None, "skipped": None},
        "steps": {"goal": steps[-1]["goal"], "average": round(sum(tracked) / len(tracked)) if tracked else None,
                  "days_at_goal": sum(1 for d in steps if d["tracked"] and d["steps"] >= d["goal"]),
                  "days": [{"date": d["date"], "tracked": d["tracked"], "steps": d["steps"]} for d in steps]},
    }


# --- notes -----------------------------------------------------------------------------------


def notes(db: Database, start: Date, end: Date) -> dict[str, Any]:
    """The week's measurements and reported activities; v1's notes, flags,
    deferred items and measurements due have no v2 counterpart."""
    span = (start.isoformat(), end.isoformat())
    return {
        "context_notes": [],
        "flags": None,
        "deferred": [],
        "due_next_week": [],
        "measurements": [dict(r) for r in db.all(
            "SELECT date, kind, value, source FROM measurements WHERE date BETWEEN ? AND ? ORDER BY date, id", span)],
        "activities": [dict(r) for r in db.all(
            "SELECT date, name, kcal FROM activities WHERE date BETWEEN ? AND ? ORDER BY date, id", span)],
    }
