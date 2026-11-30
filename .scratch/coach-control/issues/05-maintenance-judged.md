# 05: Maintenance: code's inputs, the model's number

**What to build:** `phases.maintenance_estimate` also returns its inputs: window, average intake, weight change, activity subtracted, usable weeks. Phase start and the phase review hand them to the model, which proposes a number with reasoning (e.g. early-cut water inflating it); the user's value always wins. Without enough clean weeks the model still proposes one (no refusal).

**Blocked by:** None

**Status:** ready-for-agent

- [x] Tests: inputs returned; phase start with too little data still gets a proposed number from the (fake) model and records the user's override
- [x] Schema/example for the facts
- [x] Tests green

Spec: `.scratch/coach-control/spec.md`.

## Comments

- `phases.maintenance_estimate` now always returns its inputs (`maintenance_estimate.schema.json`,
  example alongside): `value` (null below `min_window_weeks`, as before, with `missing`),
  `usable_weeks`, `min_weeks`, window `start`/`end`, `avg_intake_kcal`, `weight_change_kg`, the raw
  `back_calculated_kcal` (from 2 usable weeks, so a shaky number exists below the minimum), and
  `activity` {window, `avg_counted_kcal`, `base_kcal`, `how`}. The old `weeks` key is renamed
  `usable_weeks` (test_day_confirmation updated).
- Activity window: the estimate's window when it has a value, else the last 28 days; the
  phase-start preview now takes its activity window from there, so the model sees the same window
  the preview subtracts. A calibration value not recorded yet (e.g. run discount with a run in the
  window) gives `avg_counted_kcal: null` with `missing` instead of raising; prefill counts activity
  with the setup values recorded so far (`prefill(..., values)`).
- `weekly_facts.maintenance_base` reuses the estimate's `activity.base_kcal` (same window, params
  and planned-wrestling rule as before) and takes an optional precomputed estimate.
- Phase start: `prefill.maintenance_estimate_kcal.back_calculation`. Phase review:
  `phase_summary.maintenance_estimate.back_calculation` (`$ref` to the new schema).
- No code change was needed for "the user's value wins": `record_setup_value` already takes any
  maintenance in schema range, with or without a prefill; the test records the model's 2,400, then
  the user's 2,250, and the preview/targets use 2,250.
- Skill prose kept to the maintenance rule: phase-start PS-MAINTENANCE (propose a number with
  reasoning, never refuse, user wins, explain `activity.how`) with a carve-out in PS-NO-DEFAULTS;
  phase-review PR-MAINTENANCE (propose in words). The broader you-choose/prefill rewrite and
  coach-core's "how code computes" stay with ticket 04. coach-skills README: one Contracts row.
