"""The web page's Home: `home` (the day: food, weight, steps, training,
banner) and the details `home/weight`, `home/steps`, `home/food`, in v1's
JSON shape (coach/coach-skills/schemas/web_home*.schema.json) so the page
stays as it is, computed from v2 data as it stood on the day shown.

- Food: eaten against `targets.day_target` (base + steps + lifting + runs +
  reported activities). v2 has no planned surplus: build_up's surplus is 0
  and activity is everything above the base.
- Weight: the 7-day trend (`targets.trend_weight`) and its weekly rate. v2
  has no weight bands in code (the coach judges the rate), so vs_band, band
  and the band corridor are null; the week's prediction follows the phase's
  goal rate.
- Steps: as synced (runs already left out), the step goal and step kcal in
  force that day.
- Training: Hevy sessions (PRs from estimated 1RMs), runs, reported
  activities, each with the kcal it adds to the target; the strength trend.
- Banner (today only): open proposals and open alerts; null when neither.

Every view is `fn(db, query, now) -> dict` and only reads.
"""

import datetime
from typing import Any

from . import data
from .alerts import open_alerts
from .data import DAY, Date
from .db import Database
from .targets import day_target, phase_on, targets_on, trend_weight

MACROS = ("protein", "carbs", "fat")
HOME_WEIGHT_DAYS = 14
STEPS_DETAIL_DAYS = 14
DEFAULT_STEP_GOAL = 10_000  # before any targets row (the targets table's default)
DETAIL_WEEKS = ("1", "2", "4", "12", "26", "all")
WAIST = 12  # waist values listed in the weight detail


def home(db: Database, query: dict[str, str], now: datetime.datetime) -> dict[str, Any]:
    d = data.day(query, now)
    return {
        "date": d.isoformat(),
        "is_today": d == now.date(),
        "freshness": data.freshness(db, now),
        "banner": banner(db, d, now),
        "food": food(db, d),
        "weight": weight(db, d),
        "steps": steps(db, d, now),
        "training": training(db, d, now),
    }


# --- banner ----------------------------------------------------------------------------


def banner(db: Database, d: Date, now: datetime.datetime) -> dict[str, Any] | None:
    """Open proposals (decided in Telegram, shown on the Week page) and open
    alerts, oldest first; only on today, null when nothing is open."""
    if d != now.date():
        return None
    proposals = [dict(r) for r in db.all(
        "SELECT id, text, created_at FROM proposals WHERE status = 'open' ORDER BY id")]
    alerts = open_alerts(db)
    if not proposals and not alerts:
        return None
    return {"proposals": proposals, "alerts": alerts}


# --- food ------------------------------------------------------------------------------


def food(db: Database, d: Date) -> dict[str, Any]:
    target = day_target(db, d)
    ate = data.eaten(db, d)
    m = target["macros"] if target else None
    macros: dict[str, Any] = {k: {"eaten_g": ate[f"{k}_g"], "target_g": m[f"{k}_g"] if m else None} for k in MACROS}
    macros["fiber"] = {"eaten_g": ate["fiber_g"], "target_g": None, "target_max_g": None}  # v2 has no fiber target
    kcal = target["total_kcal"] if target else None
    return {
        "kcal": {"eaten": ate["kcal"], "target": kcal, "left": None if kcal is None else kcal - (ate["kcal"] or 0)},
        "build_up": None if target is None else {
            "base_kcal": target["base_kcal"], "activity_kcal": kcal - target["base_kcal"], "surplus_kcal": 0,
            "total_kcal": kcal},
        "logged": ate["logged"],
        "macros": macros,
    }


def food_detail(db: Database, query: dict[str, str], now: datetime.datetime) -> dict[str, Any]:
    """The check-in week holding the day, up to the day, and its total over the logged days."""
    d = data.day(query, now)
    start = data.check_in_week_start(d, db=db)
    days = []
    for x in data.dates(start, d):
        target = day_target(db, x)
        ate = data.eaten(db, x)
        days.append({"date": x.isoformat(), "eaten_kcal": ate["kcal"],
                     "target_kcal": target["total_kcal"] if target else None, "logged": ate["logged"],
                     "balance_kcal": None})  # no burn estimate in v2
    counted = [x for x in days if x["logged"] == "complete"]
    eaten_total = sum(x["eaten_kcal"] for x in counted) if counted else None
    with_target = bool(counted) and all(x["target_kcal"] is not None for x in counted)
    target_total = sum(x["target_kcal"] for x in counted) if with_target else None
    deviation = (round((eaten_total - target_total) / target_total * 100, 1)
                 if eaten_total is not None and target_total else None)
    end = start + 6 * DAY
    return {
        "date": d.isoformat(), "start": start.isoformat(), "end": end.isoformat(), "iso_week": data.iso_week(end),
        "days": days,
        "so_far": {"days_logged": len(counted), "eaten_kcal": eaten_total, "target_kcal": target_total,
                   "deviation_pct": deviation, "balance": {"kcal": None, "days": 0, "kg": None}},
    }


# --- weight ------------------------------------------------------------------------------


def weight(db: Database, d: Date) -> dict[str, Any]:
    return {
        "weigh_in": data.latest_weigh_in(db, d),
        "weekly_rate_kg": data.weekly_rate(db, d),
        "vs_band": None,
        "series": [{"date": x.isoformat(), "trend_kg": trend_weight(db, x)}
                   for x in data.dates(d - (HOME_WEIGHT_DAYS - 1) * DAY, d)],
    }


def weight_detail(db: Database, query: dict[str, str], now: datetime.datetime) -> dict[str, Any]:
    """`?weeks=` 1, 2, 4 (default), 12, 26 or all (from the first weigh-in) of
    weigh-ins and trend ending the day, every weigh-in up to the day, waist
    values and the check-in week's prediction."""
    d = data.day(query, now)
    raw = query.get("weeks") or "4"
    if raw not in DETAIL_WEEKS:
        raise data.WebError(400, "Weeks must be one of " + ", ".join(DETAIL_WEEKS) + ".")
    if raw == "all":
        first = db.value("SELECT MIN(date) FROM weigh_ins WHERE date <= ?", (d.isoformat(),))
        start = min(Date.fromisoformat(first), d - 6 * DAY) if first else d - 6 * DAY
        weeks: int | str = "all"
    else:
        weeks = int(raw)
        start = d - (weeks * 7 - 1) * DAY
    rows = {r["date"]: r for r in db.all("SELECT date, weight_kg, outlier FROM weigh_ins WHERE date BETWEEN ? AND ?",
                                         (start.isoformat(), d.isoformat()))}
    series = []
    for x in data.dates(start, d):
        row = rows.get(x.isoformat())
        series.append({"date": x.isoformat(), "kg": row["weight_kg"] if row else None,
                       "outlier": bool(row["outlier"]) if row else False, "trend_kg": trend_weight(db, x),
                       "band_low_kg": None, "band_high_kg": None})
    return {
        "date": d.isoformat(),
        "weeks": weeks,
        "weigh_in": data.latest_weigh_in(db, d),
        "trend_kg": trend_weight(db, d),
        "weekly_rate_kg": data.weekly_rate(db, d),
        "vs_band": None,
        "band": None,
        "series": series,
        "recent": [{"date": r["date"], "kg": r["weight_kg"], "outlier": bool(r["outlier"])} for r in db.all(
            "SELECT date, weight_kg, outlier FROM weigh_ins WHERE date <= ? ORDER BY date DESC", (d.isoformat(),))],
        "waist": [{"date": r["date"], "cm": r["value"]} for r in db.all(
            "SELECT date, value FROM measurements WHERE kind = 'waist_cm' AND date <= ? ORDER BY date DESC, id DESC"
            " LIMIT ?", (d.isoformat(), WAIST))],
        "prediction": prediction(db, d),
    }


def prediction(db: Database, d: Date) -> dict[str, Any] | None:
    """The check-in week holding `d`: the trend expected at its end (the trend
    the day before it plus the phase's goal rate for a week) against the trend
    on `d`. None without a trend before the week or a phase goal rate."""
    start = data.check_in_week_start(d, db=db)
    end = start + 6 * DAY
    prev, phase = trend_weight(db, start - DAY), phase_on(db, start)
    if prev is None or phase is None or phase["goal_rate_kg_week"] is None:
        return None
    predicted = round(prev + phase["goal_rate_kg_week"], 2)
    actual = trend_weight(db, d)
    return {"start": start.isoformat(), "end": end.isoformat(), "predicted_kg": predicted, "actual_kg": actual,
            "difference_kg": round(actual - predicted, 2) if actual is not None else None, "complete": d >= end}


# --- steps -------------------------------------------------------------------------------


def day_steps(db: Database, d: Date) -> dict[str, Any]:
    """The day's synced steps, the step goal in force and the step kcal of its
    target (None when not tracked or before any targets)."""
    row = db.one("SELECT steps, run_steps_removed FROM mfp_days WHERE date = ?", (d.isoformat(),))
    count = row["steps"] if row else None
    t = targets_on(db, d)
    target = day_target(db, d) if t and count is not None else None
    return {"date": d.isoformat(), "tracked": count is not None, "steps": count,
            "goal": t["step_goal"] if t else DEFAULT_STEP_GOAL, "kcal": target["steps"]["kcal"] if target else None,
            "run_steps_removed": row["run_steps_removed"] if row else 0}


def steps(db: Database, d: Date, now: datetime.datetime) -> dict[str, Any]:
    x = day_steps(db, d)
    to_go = max(0, x["goal"] - x["steps"]) if x["tracked"] else None
    return {"tracked": x["tracked"], "steps": x["steps"], "goal": x["goal"], "to_go": to_go, "kcal": x["kcal"],
            "run_steps_removed": x["run_steps_removed"], "provisional": d == now.date()}


def steps_detail(db: Database, query: dict[str, str], now: datetime.datetime) -> dict[str, Any]:
    """The 14 days ending on the day."""
    d = data.day(query, now)
    days = [day_steps(db, x) for x in data.dates(d - (STEPS_DETAIL_DAYS - 1) * DAY, d)]
    tracked = [x["steps"] for x in days if x["tracked"]]
    return {
        "date": d.isoformat(),
        "goal": days[-1]["goal"],
        "days": [{k: x[k] for k in ("date", "tracked", "steps", "kcal", "run_steps_removed")} for x in days],
        "average_steps": round(sum(tracked) / len(tracked)) if tracked else None,
        "days_tracked": len(tracked),
        "days_at_goal": sum(1 for x in days if x["tracked"] and x["steps"] >= x["goal"]),
    }


# --- training ----------------------------------------------------------------------------


def training(db: Database, d: Date, now: datetime.datetime) -> dict[str, Any]:
    """The day's sessions in two cards, each line with the kcal it adds to the
    target (null when it adds nothing or the day has no target), in time order
    (untimed last). The 14-day summary (progressing/stalls) is gone: null."""
    iso = d.isoformat()
    target = day_target(db, d)
    history = data.lift_history(db, d)
    prs = data.prs_per_session(history)
    workouts = []
    for s in db.all("SELECT id, name, start_at, minutes FROM lift_sessions WHERE date = ? ORDER BY start_at, id",
                    (iso,)):
        kcal = target["lifting"]["kcal_each"] if target else None
        workouts.append({**_line("lift", s["name"] or "Workout", _clock(s["start_at"], now), s["minutes"], kcal),
                         "prs": prs.get(s["id"], 0)})
    other = [_line("run", r["name"] or "Run", _clock(r["start_at"], now), r["minutes"],
                   (r["kcal"] or 0) if target else None, r["distance_km"])
             for r in db.all("SELECT name, start_at, minutes, distance_km, kcal FROM mfp_exercises"
                             " WHERE date = ? AND is_run = 1 ORDER BY position", (iso,))]
    other += [_line("other", r["name"], None, None, r["kcal"] if target else None)
              for r in db.all("SELECT name, kcal FROM activities WHERE date = ? ORDER BY id", (iso,))]
    return {
        "workouts": {"sessions": _by_time(workouts), "strength_trend": data.strength_trend(db, d, history=history),
                     "summary": None},
        "other_activities": {"sessions": _by_time(other)},
    }


def _line(kind: str, name: str, time: str | None, minutes: float | None, kcal: float | None,
          distance_km: float | None = None) -> dict[str, Any]:
    pace = round(minutes * 60 / distance_km) if kind == "run" and minutes and distance_km else None
    return {"type": kind, "name": name, "time": time, "minutes": round(minutes) if minutes is not None else None,
            "distance_km": round(distance_km, 2) if distance_km is not None else None, "pace_s_per_km": pace,
            "kcal_counted": round(kcal) if kcal else None}


def _by_time(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(lines, key=lambda s: (s["time"] is None, s["time"] or ""))


def _clock(start: str | None, now: datetime.datetime) -> str | None:
    """HH:MM in the coach's local time from an ISO timestamp, None if unknown."""
    if not start:
        return None
    try:
        at = datetime.datetime.fromisoformat(start.replace("Z", "+00:00"))
    except ValueError:
        return None
    if at.tzinfo is not None and now.tzinfo is not None:
        at = at.astimezone(now.tzinfo)
    return at.strftime("%H:%M")
