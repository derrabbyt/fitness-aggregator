# 02: Change any recorded value mid-phase

**What to build:** Drop "fixed for this phase" (`START_KEYS`) and "only through a proposal" (`CALIBRATION_KEYS`) in `record_setup_value`. A change is recorded from today; if it moves targets (maintenance, starting calories, calibration, cut level/goal -> deficit and band, fat g/kg, step goal) code computes old -> new targets and the MFP goal and sends a `setup_change` card; the tap writes the setup change, a new `targets` row from today and the MFP goal once. Values that don't move targets (logistics, photos, time goal) apply directly.

**Blocked by:** 01

**Status:** ready-for-agent

- [x] Tests: maintenance change -> card with old/new, tap applies targets + one MFP write; cut level change recomputes deficit and band; logistics change applies directly; nothing changes before the tap
- [x] Tests green

Spec: `.scratch/coach-control/spec.md`.

## Comments

Tests: `coach/tests/test_setup_change.py` (plus the calibration helper in `test_plan_chat.py`,
which now goes through `record_setup_value` instead of a refusal and `propose_change`).

- **Flow** (`features/setup_change.py`, called by `record_setup_value` when no setup is open):
  validate the value (schema, cut-only keys; not the phase ranges), build the new setup (a cut's
  level or goal -> `deficit_kcal` via `cut.plan`, measured from today and the current trend
  weight; a body-fat goal takes the latest estimate), compute the targets it gives
  (`setup_targets.compute`). Nothing moved -> applied directly as before (`updated`). Moved ->
  `proposals.propose(type setup_change, source user_request)` and a card: the changed values
  old -> new, the cut lines, average / base / surplus old -> new, the MFP goal old -> new with
  macros, the advice (`advice_lines`), approve / reject (no counter: the user says another value
  in chat). An older open card of the user's own change of the same keys is superseded.
  No room for carbs -> `{applied: false, problem, options}` and no card.
- **Storage, no migration (orchestrator's call):** the `proposals.type` CHECK allows only
  calorie_change / calibration_change, so a setup change is **stored as calibration_change; reported
  as setup_change when new_values has a non-calibration key** (`proposals._TYPE`, `_proposal`).
  Calibration values alone stay a `calibration_change` (same card from chat; approval through the
  existing `_apply_calibration`). Schemas (`proposal`, `web_week`, `web_home_banner`) and the web
  types gained `setup_change`; the Week page labels it "Setup change".
- **Targets** (`setup_targets.py`, core): from the targets in force, the start formula's part
  moves and approved calorie changes on top stay: base = maintenance - expected activity (when
  maintenance includes it; calibration shifts the activity as `_calibrated` does); surplus moves
  by as much as the phase's start formula moves (reverse: starting calories + week-1 increase -
  maintenance; cut: -deficit); MFP goal = base + surplus at the reference weight with the new fat;
  k re-derived from a new starting weight. "Moved" compares against the current targets at today's
  reference weight, so a change that moves nothing doesn't get a card for weight drift.
  Calibration values always get a card: they set what each session day counts, even when the
  expected average activity doesn't move.
- **The tap** (`proposals.approve` -> `setup_targets.apply`, inside the one atomic claim): the
  setup, `setup_changes` rows (source `setup_change`, **ref = the proposal id**, so ticket 03's
  `revert_setup_value` re-proposes; tested), a targets row from today, then the MFP goal through
  `mfp_goal.set_once` when the goal dict changed. The targets row's source is `setup_change` when
  the average daily target moved (it counts as a calorie change for the lockout), else
  `calibration` (like a calibration change: no lockout restart).
- **Advice** on a setup change: calibration ranges, fat outside the phase's range, week-1
  increase outside its range (`out_of_range`, no longer refusals mid-phase), plus the calorie
  rules (1–5) for the change of the average daily target, as a calorie request of that size.

**Deviations**

- **The step goal applies directly**, not through a card: it moves no number in the targets row
  or the MFP goal (only where 0 is shown, phase_setup schema), so by the "moves targets" test it's
  a direct change. The web's step-goal edit keeps working unchanged.
- **A reverse's maintenance change** moves base and surplus but not the average or the MFP goal
  (the reverse eats starting calories + increases), so its card shows that and approval writes
  no MFP goal. A cut's maintenance change moves what you eat (test: one MFP write).
- **A cut goal with a level set** doesn't change the deficit: per the phase_setup schema the
  level decides and the goal is shown against it (`cut_level` can't be null). A goal-only cut
  recomputes the deficit. Changing the level is the way to follow a new goal.
- Skills: minimal edits (coach-chat CC-SETUP, phase-start PS-CHANGE-MIDWAY, phase-cut CUT-MINI,
  TOOLS.md); ticket 04 rewrites CC-SETUP.

**Review fixes (later, on coach-control):** a target-moving value fails closed without targets in force
(refused, nothing recorded); the phase ranges and the schema's sanity limits are advice
(`setup_advice.py`), only the type and the math are hard; a cut goal set mid-cut clears the level and
drives the deficit (a level set later decides again; a goal past `max_deficit_kcal` is advice, never a
cap). The keys that can move targets are `setup_targets.MOVES_TARGETS`. The step goal deviation stands
(spec updated).
