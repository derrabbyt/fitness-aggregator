# 09: Web Setup follows the same rules, with undo buttons

**What to build:** Setup edits go through the same tools as chat (02): target-moving changes answer "sent to Telegram for your tap", others apply. Undo buttons where the web lists a recorded item: baseline resets on the lift page, context notes, reported sessions, setup values (03).

**Blocked by:** 02, 03

**Status:** ready-for-agent

- [x] View/command tests for both paths
- [x] `npx ng build` green; phone screenshot of Setup and a lift page
- [x] Tests green

Spec: `.scratch/coach-control/spec.md`.

## Comments

Tests: `coach/tests/test_web_parity.py` (17), `test_web_setup.py` updated (Activity now through
chat's tool).

- **One path for the web** (`web_setup.record` / `web_setup.outcome`): every Setup value edit runs
  `record_setup_value` through `views.run_tool`. The answer's `outcome` is `{status: applied | sent |
  waiting, message, proposal_id?}`: `sent` = "Sent to Telegram for your tap. Nothing changes until you
  approve it there." (02's setup-change card), `waiting` = the same change already has an open card,
  `applied` = "Saved. Applies from today." No room for carbs is a 400 with the problem and the
  options' texts (no card, nothing stored).
- **Phase & targets lists the phase's values** (new module `web_setup_values.py`, part `values` of
  `setup/phase-targets`, schema `web_setup_values`): maintenance, includes activity, starting
  calories, week-1 increase (reverse), starting weight, fat, cut level / goal / end date (cut), time
  goal, training block, photos; kind number/boolean/choice/date with schema ranges; "Propose" when
  the key can move targets. New command `setup/phase-value {key, value}` -> `{outcome, section}`.
  Open setup-change cards are listed as `pending`. Calibration stays on Activity values, logistics
  on Messaging, the step goal on its row. **A cut's goal is shown read-only** ("Change it in
  Telegram"): it's an object (weight or body fat + date); the web refuses it with that reason.
- **Activity values now go through `record_setup_value`** (was `propose_change`), so the web sends
  the same card as chat (old -> new targets, MFP goal, approve / reject; no counter). One value per
  request ("Change one value at a time."; the page only ever sends one). Consequence: a value
  outside the setup schema (run discount 1.5) is now refused with chat's reason instead of a card
  with the range as advice (02's ranges-as-advice still applies to the phase ranges). Response
  keeps `proposal` (null when applied) and adds `outcome`.
- **Undo on the web** (03's `revert_setup_value`): `setup_undo.undo_of(coach, key)` says what a
  revert would do: `{valid_from, back_to, back_to_text, needs_tap}` (null when the value is as set
  at the start, or while a setup is open). `back_to` is the phase default when the key had no value
  before (e.g. "5 weeks (default)"). The views carry it: each phase value's `undo`,
  `step_goal.undo`, Messaging and Activity `undo` by field. `setup/revert` now also returns
  `outcome` (a change that came with new targets goes back through a card: `sent`). The tool was
  refactored onto the same helper (`_latest`, `_needs_tap`), behaviour unchanged.
- **Lift page**: lists every baseline reset (reason · first session) with Undo (`lift/unreset
  {exercise_id, from_date}`); the row's value is now the count. Context notes (delete) and this
  week's sessions (Undo / Remove an extra) already had their undo; no change.
- `setup/step-goal` returns the full rendered view (with the `values` part). Labels added to
  `setup_targets.LABELS`: end date, time goal, training block, progress photos.
- **ng build**: the 02 type changes built clean on `coach-control` (the image build runs
  `npx ng build`); with this ticket's changes the build is green too, no warnings.
- **Screenshots** (phone 390 px, page-tall, light and dark), in
  `/tmp/claude-1000/-home-debian-projects-fitness-aggregator--claude-worktrees-coach-control-spec/593d43ee-bf6b-4130-8836-a8cfb082b42e/scratchpad/w09/shots/`:
  `phone-setup-phase-targets`, `phone-setup-phase-targets-sent` (cut level proposed: the notice),
  `phone-setup-activity`, `phone-setup-messaging`, `phone-lift` (each `-light` / `-dark`). Fixtures are
  real views dumped through the Coach seam with the fakes (`w09/test_dump09.py`: the cut of test_cut
  with a training block, step goal, evening time and lifting kcal changed and a maintenance card
  open; bench with two resets); `w09/shoot09.py` serves the built dist with Playwright route
  interception, no network.
- **Deviation:** the tests were written as one batch before the implementation, not one per cycle.

**Review fixes (later, on coach-control):** a cut's goal is editable on the web (kind `goal`: weight or
body fat and a date, through `record_setup_value`); number inputs carry only the hard limits, a value
outside its sensible range is sent with `outcome.advice`. Activity values out of range are cards again.
