"""The system prompt: the guidelines, then what the coach should always know
(profile, notes, training plan, phase and targets, open proposals, a compact
data summary, the running summary, today's date).

The time of day isn't in here: each user message carries its own timestamp
(agent.py), so the system prompt stays the same through a day's chat and the
replayed history keeps hitting the prompt cache."""

import datetime
from pathlib import Path
from statistics import mean

from .db import Database

GUIDELINES = Path(__file__).with_name("guidelines.md")
WEEKS = 4


def build_system(db: Database, now: datetime.datetime) -> list[dict]:
    """System blocks for the API: the guidelines and the context."""
    today = now.date()
    parts = [
        f"Today is {today:%A, %Y-%m-%d}.",
        _section("Profile", _profile(db)),
        _section("Notes (the user's; add or remove them only when asked)", _notes(db)),
        _section("Training plan (a rough outline, not a schedule)", _plan(db)),
        _section("Phase and targets", _phase(db, today)),
        _section("Open proposals", _proposals(db)),
        _section("Data", data_summary(db, today)),
        _section("Summary of the earlier conversation", _summary(db)),
    ]
    return [
        {"type": "text", "text": GUIDELINES.read_text(encoding="utf-8")},
        {"type": "text", "text": "\n\n".join(parts)},
    ]


def _section(title: str, body: str) -> str:
    return f"## {title}\n\n{body or '(none)'}"


def _profile(db: Database) -> str:
    return "\n".join(f"- {r['key']}: {r['value']}" for r in db.all("SELECT key, value FROM profile ORDER BY key"))


def _notes(db: Database) -> str:
    return "\n".join(f"- [{r['id']}] {r['text']}" for r in db.all("SELECT id, text FROM notes ORDER BY id"))


def _plan(db: Database) -> str:
    return db.value("SELECT text FROM training_plan ORDER BY id DESC LIMIT 1") or ""


def _summary(db: Database) -> str:
    return db.value("SELECT text FROM summary ORDER BY id DESC LIMIT 1") or ""


def _phase(db: Database, today: datetime.date) -> str:
    lines = []
    p = db.one("SELECT * FROM phases WHERE end_date IS NULL ORDER BY id DESC LIMIT 1")
    if p:
        week = (today - datetime.date.fromisoformat(p["start_date"])).days // 7 + 1
        line = f"Phase: {p['kind']} since {p['start_date']} (week {week})"
        if p["goal_rate_kg_week"] is not None:
            line += f", goal {p['goal_rate_kg_week']:+.2f} kg/wk"
        lines.append(line + (f"; {p['note']}" if p["note"] else ""))
    else:
        lines.append("Phase: none running")
    t = db.one("SELECT * FROM targets WHERE valid_from <= ? ORDER BY valid_from DESC, id DESC LIMIT 1",
               (today.isoformat(),))
    if t:
        lines.append(f"Targets since {t['valid_from']}: base {t['base_kcal']:.0f} kcal (= MFP goal), "
                     f"protein {t['protein_g_per_kg']} g/kg, fat {t['fat_g_per_kg']} g/kg, "
                     f"step goal {t['step_goal']}, lifting {t['lifting_kcal']:.0f} kcal/session, "
                     f"{t['kcal_per_step_at_70kg']} kcal/step at 70 kg")
    return "\n".join(lines)


def _proposals(db: Database) -> str:
    rows = db.all("SELECT id, text, changes, created_at FROM proposals WHERE status = 'open' ORDER BY id")
    return "\n".join(f"- [{r['id']}] {r['created_at'][:10]}: {r['text']} {r['changes']}" for r in rows)


def data_summary(db: Database, today: datetime.date) -> str:
    """The last few weeks as weekly averages, and the last 7 days day by day."""
    monday = today - datetime.timedelta(days=today.weekday())
    first = monday - datetime.timedelta(weeks=WEEKS)
    days = _days(db, first, today)
    lines = ["Weeks (Monday; averages over the days that have a value):"]
    previous = None
    for i in range(WEEKS + 1):
        start = first + datetime.timedelta(weeks=i)
        week = [d for d in days if start <= d["date"] < start + datetime.timedelta(days=7)]
        weight = _avg(week, "weight")
        change = f" ({weight - previous:+.2f})" if weight is not None and previous is not None else ""
        previous = weight if weight is not None else previous
        logged = [d for d in week if d["kcal"] is not None]
        lines.append(
            f"- {start}{' (so far)' if start == monday else ''}: weight {_fmt(weight, '.2f')} kg{change}"
            f" from {sum(d['weight'] is not None for d in week)} weigh-ins; "
            f"intake {_fmt(_avg(week, 'kcal'), '.0f')} kcal, protein {_fmt(_avg(week, 'protein'), '.0f')} g"
            f" ({len(logged)} days logged, {sum(d['complete'] for d in week)} completed); "
            f"steps {_fmt(_avg(week, 'steps'), '.0f')}; lifts {sum(d['lifts'] for d in week)}; "
            f"runs {sum(len(d['runs']) for d in week)}"
        )
    lines.append("\nLast 7 days:")
    for d in days[-7:]:
        extra = [f"lift {n}" for n in d["lift_names"]]
        extra += [f"run {r['distance_km'] or '?'} km {r['kcal'] or '?'} kcal" for r in d["runs"]]
        extra += [f"{a['name']} {a['kcal']:.0f} kcal" for a in d["activities"]]
        lines.append(
            f"- {d['date']:%a %Y-%m-%d}: weight {_fmt(d['weight'], '.1f')}, "
            f"{_fmt(d['kcal'], '.0f')} kcal, P {_fmt(d['protein'], '.0f')} C {_fmt(d['carbs'], '.0f')} "
            f"F {_fmt(d['fat'], '.0f')} ({d['entries']} entries{', completed' if d['complete'] else ''}), "
            f"steps {_fmt(d['steps'], '.0f')}" + (f"; {', '.join(extra)}" if extra else "")
        )
    return "\n".join(lines)


def _days(db: Database, first: datetime.date, last: datetime.date) -> list[dict]:
    a, b = first.isoformat(), last.isoformat()
    mfp = {r["date"]: r for r in db.all("SELECT * FROM mfp_days WHERE date BETWEEN ? AND ?", (a, b))}
    weights = {r["date"]: r["weight_kg"] for r in
               db.all("SELECT date, weight_kg FROM weigh_ins WHERE outlier = 0 AND date BETWEEN ? AND ?", (a, b))}
    lifts, runs, acts = {}, {}, {}
    for r in db.all("SELECT date, name FROM lift_sessions WHERE date BETWEEN ? AND ? ORDER BY start_at", (a, b)):
        lifts.setdefault(r["date"], []).append(r["name"] or "session")
    for r in db.all("SELECT * FROM mfp_exercises WHERE is_run = 1 AND date BETWEEN ? AND ? ORDER BY position", (a, b)):
        runs.setdefault(r["date"], []).append(dict(r))
    for r in db.all("SELECT * FROM activities WHERE date BETWEEN ? AND ? ORDER BY id", (a, b)):
        acts.setdefault(r["date"], []).append(dict(r))
    out, day = [], first
    while day <= last:
        key, m = day.isoformat(), mfp.get(day.isoformat())
        out.append({
            "date": day, "weight": weights.get(key),
            "kcal": m["kcal"] if m else None, "protein": m["protein_g"] if m else None,
            "carbs": m["carbs_g"] if m else None, "fat": m["fat_g"] if m else None,
            "entries": m["food_entries"] if m else 0, "complete": bool(m and m["complete"]),
            "steps": m["steps"] if m else None,
            "lifts": len(lifts.get(key, [])), "lift_names": lifts.get(key, []),
            "runs": runs.get(key, []), "activities": acts.get(key, []),
        })
        day += datetime.timedelta(days=1)
    return out


def _avg(days: list[dict], key: str) -> float | None:
    values = [d[key] for d in days if d[key] is not None]
    return mean(values) if values else None


def _fmt(value: float | None, spec: str) -> str:
    return "–" if value is None else format(value, spec)

