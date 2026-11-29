# 03: Undo anything the coach recorded

**What to build:** New chat tools + web commands: `unmark_baseline_reset(exercise_id, from_date?)`, delete an extra session, revert a setup change to the previous value. The "not a reset" button also deletes a reset made earlier for that session/day. Baseline resets become idempotent (one row per exercise and date). Classification, pause and session status already take the opposite value (skills say so in 04).

**Blocked by:** None

**Status:** ready-for-agent

- [x] Tests: unmark a reset (lift history re-judged), not-a-reset removes an earlier note-based reset, duplicate reset same day stored once, extra session deleted, setup change reverted
- [x] Tests green

Spec: `.scratch/coach-control/spec.md`.

## Comments

Tests: `coach/tests/test_undo.py`.

- **Resets** (`progression.py`): `mark_reset` keeps one row per exercise and day
  (deduped in code, no migration; older duplicates stay but act as one, and
  undo removes them together). `unmark_reset(coach, exercise_id, from_date=None)`
  removes that day's reset (default the latest), `resets(coach, exercise_id)`
  lists them. Chat tool `unmark_baseline_reset(exercise_id, from_date?)` in
  `features/training_feedback.py` (refuses naming the resets there are); web
  `lift/unreset {exercise_id, from_date?}` in `web_lift.py`.
- **Not a reset**: the tap also removes the resets that make that session a
  new baseline (`progression.unmark_resets_of_session`): one given for the
  session, or one dated after the exercise's previous session and on or
  before this one. A reset that started an earlier session stays.
- **Extra session**: already possible (`set_session_status` `clear` +
  `extra_id`, web `setup/training-plan/session`); only a test was added.
- **Setup change**: new module `features/setup_undo.py`, chat tool
  `revert_setup_value(key)` and web `setup/revert {key}`. The latest
  `setup_changes` row of the key goes back one step. A direct change
  (source `setup_value`, no ref) is deleted and `phases.setup` gets the value
  before (no tap). A change that came with new targets (calibration, or
  ticket 02's setup-change card if it stores another source or a ref) is
  recorded back through `record_setup_value`, so it follows 02's card flow;
  until 02 lands that refuses calibration and start keys. The test checks only
  that targets don't move without a tap, so it holds either way. **For 02:**
  if the tap writes its `setup_changes` row with source `setup_value`, give it
  the proposal id as `ref` so the revert doesn't delete it directly.
- `TOOLS.md` lists both new tools; the skills prose (CC-UNDO) is left to 04.
