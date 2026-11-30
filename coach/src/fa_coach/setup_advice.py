"""Setup values outside their sensible range are advice, never a refusal
(coach-control review): the user's values are never blocked by ranges. Only
the arithmetic stays hard: a value's type and what the math needs (the
phase_setup schema's own keywords: a positive number where one is needed, a
discount of 0 or more), and room for carbs (`macro_room`).

`advice(skills, phase_id, values)` lists, for `values` (`phases.flat_setup`
keys), what is outside:
- the schema's `advised` range of the value (starting calories 800–6000,
  maintenance 1000–7000, run discount above 0 and at most 1, step goal
  1000–40000, ...; a goal's weight or body fat too),
- the phase's fat range (`macros.fat_g_per_kg_min..max`) and week-1 increase
  range (`start.week1_increase_kcal`),
- a cut's deficit above `cut.max_deficit_kcal` (a goal that needs more).
Each item is {key, text}. The texts go on the setup-change card ("The coach
advises against it"), on the phase-start preview, in the tool results the
model passes on, and in the web's answer.
"""

from typing import Any

from jsonschema import Draft202012Validator

from . import cut, setup_targets


def advice(skills, phase_id: str, values: dict[str, Any]) -> list[dict[str, str]]:
    schema = skills.schema("phase_setup")["properties"]
    p = skills.params(phase_id)
    out: list[dict[str, str]] = []
    for key, value in values.items():
        if key.startswith("logistics."):
            rule = schema["logistics"]["properties"].get(key.split(".", 1)[1], {})
        else:
            rule = schema.get(key, {})
        out += [{"key": key, "text": text} for text in _outside(key, value, rule)]
        out += [{"key": key, "text": text} for text in _phase_range(p, phase_id, key, value)]
    return out


def texts(items: list[dict[str, str]]) -> list[str]:
    return [item["text"] for item in items]


def _outside(key: str, value: Any, rule: dict[str, Any], what: str | None = None) -> list[str]:
    """The `advised` ranges `value` misses, in `rule` and (for an object such
    as a cut's goal) in the branch and properties that hold it."""
    if value is None or isinstance(value, bool):
        return []
    if isinstance(value, dict):
        branch = next((b for b in rule.get("oneOf", []) if Draft202012Validator(b).is_valid(value)), rule)
        props = branch.get("properties", {})
        return [t for k, v in value.items() if k in props
                for t in _outside(k, v, props[k], f"{setup_targets.label(key)} {k.replace('_', ' ')}")]
    advised = rule.get("advised")
    if not advised or not isinstance(value, (int, float)) or Draft202012Validator(advised).is_valid(value):
        return []
    name = what or setup_targets.label(key)
    shown = setup_targets.value_text(key, value) if what is None else f"{value:g}"
    low = advised.get("minimum", advised.get("exclusiveMinimum"))
    high = advised.get("maximum")
    if low is not None and high is not None:
        sensible = f"{_n(low)}–{_n(high)}" if "minimum" in advised else f"above {_n(low)} and at most {_n(high)}"
    elif low is not None:
        sensible = f"at least {_n(low)}" if "minimum" in advised else f"above {_n(low)}"
    else:
        sensible = f"at most {_n(high)}"
    return [f"{name} {shown} is outside the sensible range ({sensible})"]


def _phase_range(p: dict[str, Any], phase_id: str, key: str, value: Any) -> list[str]:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return []
    if key == "fat_g_per_kg_start":
        low, high = p["macros"]["fat_g_per_kg_min"], p["macros"]["fat_g_per_kg_max"]
        if value < low or (high is not None and value > high):
            span = f"{low:g}–{high:g}" if high is not None else f"at least {low:g}"
            return [f"Fat {value:g} g/kg is outside this phase's {span} g/kg"]
    if key == "week1_increase_kcal":
        bounds = p["start"].get("week1_increase_kcal")
        if bounds and not bounds[0] <= value <= bounds[1]:
            return [f"Week-1 increase {value:g} kcal is outside this phase's {bounds[0]}–{bounds[1]} kcal"]
    if key == "deficit_kcal" and phase_id == cut.PHASE_ID:
        most = p["cut"]["max_deficit_kcal"]
        if value > most:
            return [f"A deficit of {_n(value)} kcal a day is more than the cut's maximum of {_n(most)} kcal "
                    "(hunger, adherence and muscle get hard)"]
    return []


def _n(x: float) -> str:
    return f"{x:,}" if float(x).is_integer() and abs(x) >= 1000 else f"{x:g}"

