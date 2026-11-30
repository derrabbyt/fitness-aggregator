# 01: Your requests: warn, apply on a tap

**What to build:** Proposals with source `user_request` / `user_counter` are never `blocked_by_guardrail`: violations are computed and stored as advice, the card lists them under "The coach advises against" and one tap applies. Weekly-decision and phase-review proposals still block. Only arithmetic stays hard: carbs >= 0 and a target > 0; when protein + fat exceed a target, the tool returns options (protein at its range's low end, fat at its floor, the largest change that fits) instead of an error, at phase start too (the aggressive-cut case).

**Blocked by:** None

**Status:** ready-for-agent

- [x] Tests: a request breaking max change + lockout + confirmation opens a card with all three as advice, tap applies once; a weekly verdict's proposal still blocks; carbs < 0 returns options (chat and phase start)
- [x] Card text + schema/web types if the proposal shape changes
- [x] Tests green

Spec: `.scratch/coach-control/spec.md`.

## Comments

**Shape for ticket 02 (and anything that shows a user proposal):**

- `proposals.USER_SOURCES = ("user_request", "user_counter")`, `proposals.HARD = ("invalid_values",)`.
  A user proposal is `blocked_by_guardrail` only for a `HARD` violation; every other violation is
  stored as before (`violations`, `details`, `guardrail.passed: false`) but the status is `open`.
- Every proposal dict has `advice`: for a user source, the `guardrail.details` items whose
  violation isn't `HARD` (`{violation, text, earliest_checkin}`); `[]` for the coach's own
  (weekly_decision, phase_review). Derived in `proposals._proposal` from the stored details, so no
  migration. In `proposal.schema.json`.
- The card: `features/proposals.advice_lines(result)` renders `advice` as
  "The coach advises against it:" + one "- text" line each; `send_card` puts it under the reason.
  A setup-change card can reuse it with any dict that has an `advice` list.
- Arithmetic: `fa_coach/macro_room.py` (no DB). `problem(p, weight, kcal)` (carbs >= 0 means
  kcal >= protein x 4 + fat x 9 at the reference weight; that is also > 0),
  `change_options(p, weight, rest_kcal, delta)`, `start_options(...)`, `fat_floor_as_is(...)`,
  and `NoRoom(ValueError)` with `.problem` / `.options`. The rest-day target (the MFP goal,
  base + surplus) is the one checked: it's the lowest target.
- `propose()` returns `options` (not stored) next to the stored proposal when there's no room:
  `smaller_change` / `larger_change` (`delta_kcal`), `fat_at_floor` (`fat_g_per_kg`, `delta_kcal`).
  `phases.preview` raises `macro_room.NoRoom`; `start_phase` returns
  `{previewed: false, problem, options}` (not an error): `smaller_deficit` (`deficit_kcal`,
  `levels_that_fit`) for a cut, `higher_start` (`rest_day_kcal_needed`) otherwise, plus
  `fat_at_floor` when the values as asked would fit with fat at its floor.

**Decisions / deviations**

- No protein option: the params have no protein range (one `macros.protein_g_per_kg` per phase,
  SPEC.md "~2.0 / ~2.5 g/kg"), so "protein at its range's low end" has nothing to read. Adding a
  `protein_g_per_kg_min` is a user decision (open question).
- Calibration ranges (`phase_setup` schema) are a new violation `out_of_range`: advice on the
  user's own proposal, still a block on the coach's (phase review). `invalid_values` (hard) is
  now: another key than the three calibration values, a value below 0 (a kcal count or discount
  below 0 isn't a value), or no room for carbs. So `run_kcal_discount: 1.5` from chat or the
  web now opens a card with the range as advice.
- The fat floor option is offered even though `fat_g_per_kg_start` is still fixed mid-phase
  until ticket 02 lets it change.
- A counter blocked by arithmetic says "can't apply" with the reason and the options; the
  original proposal stays open (as before).
- Web: `/setup/activity` refuses only with the hard reason + options (the percent rewording of the
  range message was dropped: range texts no longer reach an error). The week page's proposal card
  shows "The coach advises against it:" above the guardrail lines when the proposal isn't
  blocked; the web schema is unchanged (description only).
- Skills: minimal edits only (coach-chat CC-REQUEST / CC-COUNTER, phase-start PS-PREVIEW, TOOLS.md);
  ticket 04 rewrites CC-REQUEST.

**Review fixes (later, on coach-control):** the setup ranges are advice everywhere now, not only on a
user proposal: `run_kcal_discount: 1.5` from chat or the web is again a card with the range as advice
(`setup_advice.py`; ticket 09's refusal of it is gone). `HARD` is `BLOCKS_USER_REQUESTS`, `_TYPE`
`STORED_TYPE`.
