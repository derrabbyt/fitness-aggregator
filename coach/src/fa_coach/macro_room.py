"""Room for carbs (coach-control spec, "My requests"): the one hard limit on
a target the user asks for. Protein and fat are fixed in g/kg of the
reference weight (`phases.macros`) and carbs take the rest, so a target needs
at least protein x 4 + fat x 9 kcal (which is also more than 0). The rest-day
target (the MFP goal) is the lowest one, so that is the one checked.

When there is no room, code doesn't just refuse: `change_options` and
`start_options` say what would fit, as dicts {option, text, ...} the model
offers:
- `smaller_change` (`larger_change` when even the current target has no
  room): `delta_kcal`, the largest calorie change that leaves carbs >= 0.
- `fat_at_floor`: `fat_g_per_kg` (the phase's `macros.fat_g_per_kg_min`)
  and `delta_kcal`, the change as asked when it fits with fat at its floor,
  else the largest that does. Only when fat is above its floor. At a phase
  start and for a calibration change (`fat_floor_as_is`) without
  `delta_kcal`, and only when the values as asked fit then.
- `smaller_deficit` (phase start of a cut): `deficit_kcal`, the largest
  deficit that fits, and `levels_that_fit`.
- `higher_start` (phase start of another phase): `rest_day_kcal_needed`.
Protein has no range in the params (one `macros.protein_g_per_kg` per phase),
so there is no protein option.
"""

import math
from typing import Any

from . import cut


class NoRoom(ValueError):
    """Protein and fat alone exceed a target. `options` says what would fit."""

    def __init__(self, problem: str, options: list[dict[str, Any]]):
        super().__init__(problem)
        self.problem = problem
        self.options = options


def floor_kcal(p: dict[str, Any], weight_kg: float, fat_g_per_kg: float | None = None) -> float:
    """The kcal protein and fat take on their own (carbs 0)."""
    m = p["macros"]
    fat = m["fat_g_per_kg_start"] if fat_g_per_kg is None else fat_g_per_kg
    return (m["protein_g_per_kg"] * 4 + fat * 9) * weight_kg


def problem(p: dict[str, Any], weight_kg: float, kcal: float, what: str = "the rest-day target") -> str | None:
    """None when `kcal` leaves room for carbs, else the sentence saying why not."""
    need = floor_kcal(p, weight_kg)
    if kcal >= need:
        return None
    return (f"{what} would be {round(kcal):,} kcal, but protein and fat alone take {math.ceil(need):,} kcal at "
            f"{weight_kg:g} kg, so carbs would be below 0")


def _fat_floor(p: dict[str, Any]) -> float | None:
    """The phase's fat floor when fat is above it (else None: nothing to lower)."""
    m = p["macros"]
    return m["fat_g_per_kg_min"] if m["fat_g_per_kg_start"] > m["fat_g_per_kg_min"] else None


def change_options(p: dict[str, Any], weight_kg: float, rest_kcal: float, delta: float) -> list[dict[str, Any]]:
    """What fits instead of `delta` (a calorie change) on a rest day of `rest_kcal` now."""
    out = []
    fit = math.ceil(floor_kcal(p, weight_kg) - rest_kcal)
    if fit != 0 and fit != round(delta):
        kind = "smaller_change" if abs(fit) < abs(delta) and (fit > 0) == (delta > 0) else "larger_change"
        out.append({"option": kind, "delta_kcal": fit,
                    "text": f"{fit:+,} kcal a day instead: the largest change that leaves room for carbs "
                            f"(a rest day of {round(rest_kcal + fit):,} kcal)."})
    fat = _fat_floor(p)
    if fat is not None:
        fit_fat = math.ceil(floor_kcal(p, weight_kg, fat) - rest_kcal)
        as_asked = rest_kcal + delta >= floor_kcal(p, weight_kg, fat)
        change = round(delta) if as_asked else fit_fat
        out.append({"option": "fat_at_floor", "fat_g_per_kg": fat, "delta_kcal": change,
                    "text": f"Fat at its floor, {fat:g} g/kg (now {p['macros']['fat_g_per_kg_start']:g}): "
                            + (f"{change:+,} kcal a day fits then." if as_asked
                               else f"up to {change:+,} kcal a day fits then.")})
    return out


def start_options(p: dict[str, Any], setup: dict[str, Any], base: float, rest_kcal: float,
                  weight_kg: float) -> list[dict[str, Any]]:
    """What fits at a phase start whose rest day (`rest_kcal`, base `base`) has no room for carbs."""
    out = []
    need = floor_kcal(p, weight_kg)
    if setup["phase_id"] == cut.PHASE_ID:
        deficit = math.floor(base - need)
        if deficit > 0:
            levels = [name for name in cut.LEVELS if p["cut"]["levels_kcal"][name] <= deficit]
            out.append({"option": "smaller_deficit", "deficit_kcal": deficit, "levels_that_fit": levels,
                        "text": f"A deficit of at most {deficit:,} kcal a day leaves room for carbs"
                                + (f" ({', '.join(levels)} fit{'s' if len(levels) == 1 else ''})." if levels
                                   else "; no level is that small, a goal with a later date is.")})
    else:
        out.append({"option": "higher_start", "rest_day_kcal_needed": math.ceil(need),
                    "text": f"A rest day needs at least {math.ceil(need):,} kcal for protein and fat: check the "
                            "starting calories and the maintenance estimate."})
    out += fat_floor_as_is(p, weight_kg, rest_kcal)
    return out


def fat_floor_as_is(p: dict[str, Any], weight_kg: float, rest_kcal: float) -> list[dict[str, Any]]:
    """[the fat_at_floor option] when a rest day of `rest_kcal` fits with fat at its floor, else []."""
    fat = _fat_floor(p)
    if fat is None or rest_kcal < floor_kcal(p, weight_kg, fat):
        return []
    return [{"option": "fat_at_floor", "fat_g_per_kg": fat,
             "text": f"Fat at its floor, {fat:g} g/kg (now {p['macros']['fat_g_per_kg_start']:g}): the values as "
                     "asked fit then."}]
