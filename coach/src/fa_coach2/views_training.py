"""The web Training page: GET /api/coach/training and GET /api/coach/lift?id=.

A session's best set is its heaviest working set: not a warm-up, 4-20 reps,
the heaviest load (more reps break a tie). Its estimated 1RM is Epley,
load x (1 + reps / 30). Bodyweight lifts use bodyweight (trend weight that
day) plus added weight, minus assistance. The PR is the best e1RM ever.
No status labels: the coach judges progress.
"""

import datetime
from typing import Any

from . import targets
from .db import Database

Date = datetime.date
DAY = datetime.timedelta(days=1)

LIFT_WEEKS = 16  # lifts trained in these weeks are listed
ACTIVITY_DAYS = 28
SERIES_SESSIONS = 12  # points in a lift's small chart on the list
REPS = (4, 20)
# Hevy exercise types loaded with bodyweight: +1 x added weight, -1 x assistance.
BODYWEIGHT_TYPES = {"bodyweight_reps": 1, "bodyweight_weighted": 1, "reps_only": 1, "bodyweight_assisted_reps": -1}


def e1rm(load: float, reps: int) -> float:
    """Epley estimated 1RM."""
    return round(load * (1 + reps / 30), 1)


def training(db: Database, query: dict[str, str], now: datetime.datetime) -> dict[str, Any]:
    """Every lift trained in the last 16 weeks (alphabetically) and the
    activities of the last 28 days (newest first)."""
    today = now.date()
    since = (today - (LIFT_WEEKS * 7 - 1) * DAY).isoformat()
    lifts = []
    for lift in all_lifts(db).values():
        sessions = lift["sessions"]
        if sessions[-1]["date"] < since:
            continue
        rated = [s for s in sessions if s["best"]]
        lifts.append({
            "id": lift["id"],
            "name": lift["name"],
            "bodyweight": lift["bodyweight"],
            "last_date": sessions[-1]["date"],
            "latest": sessions[-1]["best"],
            "pr": _pr(sessions),
            "series": [{"date": s["date"], "e1rm_kg": s["best"]["e1rm_kg"]} for s in rated[-SERIES_SESSIONS:]],
        })
    lifts.sort(key=lambda x: (x["name"].casefold(), x["id"]))
    return {
        "date": today.isoformat(),
        "lifts": lifts,
        "activities": activities(db, today - (ACTIVITY_DAYS - 1) * DAY, today),
    }


def lift(db: Database, query: dict[str, str], now: datetime.datetime) -> dict[str, Any]:
    """One lift's whole history: sessions newest first, the e1RM series oldest
    first, the PR. Raises LookupError for an id not in the Hevy history."""
    lift_id = query.get("id") or ""
    data = all_lifts(db, lift_id).get(lift_id)
    if data is None:
        raise LookupError(f"There is no lift {lift_id!r} in the synced Hevy history.")
    sessions = data["sessions"]
    best = 0.0
    for s in sessions:  # a PR beats every earlier session; the first one sets the mark
        e = s["best"]["e1rm_kg"] if s["best"] else 0.0
        s["pr"] = best > 0 and e > best
        best = max(best, e)
    return {
        "date": now.date().isoformat(),
        "id": data["id"],
        "name": data["name"],
        "bodyweight": data["bodyweight"],
        "last_date": sessions[-1]["date"],
        "latest": sessions[-1]["best"],
        "pr": _pr(sessions),
        "series": [{"date": s["date"], "e1rm_kg": s["best"]["e1rm_kg"], "pr": s["pr"]} for s in sessions if s["best"]],
        "sessions": [{k: s[k] for k in ("date", "session_id", "sets", "best", "pr")} for s in reversed(sessions)],
    }


def activities(db: Database, start: Date, end: Date) -> list[dict[str, Any]]:
    """Runs (from MFP, Strava's kcal as they are) and reported activities from
    `start` to `end`, newest first."""
    span = (start.isoformat(), end.isoformat())
    runs = [{"date": r["date"], "kind": "run", "name": r["name"], "distance_km": r["distance_km"],
             "minutes": r["minutes"], "pace_min_km": _pace(r["distance_km"], r["minutes"]),
             "kcal": round(r["kcal"]) if r["kcal"] is not None else None}
            for r in db.all("SELECT * FROM mfp_exercises WHERE is_run = 1 AND date BETWEEN ? AND ?"
                            " ORDER BY date DESC, position DESC", span)]
    reported = [{"date": r["date"], "kind": "reported", "name": r["name"], "distance_km": None, "minutes": None,
                 "pace_min_km": None, "kcal": round(r["kcal"])}
                for r in db.all("SELECT * FROM activities WHERE date BETWEEN ? AND ? ORDER BY date DESC, id DESC",
                                span)]
    return sorted(runs + reported, key=lambda a: a["date"], reverse=True)  # stable: runs first within a day


def _pace(km: float | None, minutes: float | None) -> float | None:
    return round(minutes / km, 2) if km and minutes else None


def _pr(sessions: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The session with the best e1RM (the earliest on a tie): {date, ...its best set}."""
    best = None
    for s in sessions:
        if s["best"] and (best is None or s["best"]["e1rm_kg"] > best["e1rm_kg"]):
            best = {"date": s["date"], **s["best"]}
    return best


def all_lifts(db: Database, only: str | None = None) -> dict[str, dict[str, Any]]:
    """{lift id: {id, name, bodyweight, sessions}}, sessions oldest first,
    each {date, session_id, sets, best}. The id is Hevy's exercise template
    id (the title when there is none); the name is the latest title."""
    rows = db.all(
        "SELECT s.id AS session_id, s.date, e.position AS ex_pos, coalesce(e.exercise_id, e.title) AS lift_id,"
        " e.title, e.exercise_type, t.position AS set_pos, t.type, t.weight_kg, t.reps"
        " FROM lift_sessions s JOIN lift_exercises e ON e.session_id = s.id"
        " LEFT JOIN lift_sets t ON t.session_id = s.id AND t.exercise_position = e.position"
        " WHERE coalesce(e.exercise_id, e.title) IS NOT NULL AND (? IS NULL OR coalesce(e.exercise_id, e.title) = ?)"
        " ORDER BY s.date, s.start_at, s.id, e.position, t.position", (only, only))
    lifts: dict[str, dict[str, Any]] = {}
    weights: dict[str, float | None] = {}
    for r in rows:
        lift = lifts.setdefault(r["lift_id"], {"id": r["lift_id"], "sessions": []})
        lift["name"] = r["title"] or r["lift_id"]
        sign = BODYWEIGHT_TYPES.get(r["exercise_type"] or "")
        lift["bodyweight"] = sign is not None
        if not lift["sessions"] or lift["sessions"][-1]["session_id"] != r["session_id"]:
            lift["sessions"].append({"date": r["date"], "session_id": r["session_id"], "sets": [], "best": None})
        session = lift["sessions"][-1]
        if r["set_pos"] is None:
            continue  # an exercise without sets
        session["sets"].append({"type": r["type"], "weight_kg": r["weight_kg"], "reps": r["reps"]})
        top = _working(r, sign, weights, db)
        if top and (session["best"] is None or (top["effective_load_kg"], top["reps"])
                    > (session["best"]["effective_load_kg"], session["best"]["reps"])):
            session["best"] = top
    return lifts


def _working(r: Any, sign: int | None, weights: dict[str, float | None], db: Database) -> dict[str, Any] | None:
    """The set as {load_kg, reps, effective_load_kg, e1rm_kg} if it is a working set, else None."""
    if r["type"] == "warmup" or r["reps"] is None or not REPS[0] <= r["reps"] <= REPS[1]:
        return None
    load = r["weight_kg"] or 0.0
    effective = load
    if sign is not None:
        if r["date"] not in weights:
            weights[r["date"]] = targets.trend_weight(db, r["date"]) or db.value(
                "SELECT weight_kg FROM weigh_ins WHERE outlier = 0 ORDER BY date LIMIT 1")
        bodyweight = weights[r["date"]]
        if bodyweight is None:
            return None  # no weigh-in at all: no load to estimate from
        effective = round(bodyweight + sign * load, 2)
    if effective <= 0:
        return None
    return {"load_kg": load, "reps": r["reps"], "effective_load_kg": effective, "e1rm_kg": e1rm(effective, r["reps"])}
