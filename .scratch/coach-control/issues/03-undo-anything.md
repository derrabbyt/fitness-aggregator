# 03: Undo anything the coach recorded

**What to build:** New chat tools + web commands: `unmark_baseline_reset(exercise_id, from_date?)`, delete an extra session, revert a setup change to the previous value. The "not a reset" button also deletes a reset made earlier for that session/day. Baseline resets become idempotent (one row per exercise and date). Classification, pause and session status already take the opposite value (skills say so in 04).

**Blocked by:** None

**Status:** ready-for-agent

- [ ] Tests: unmark a reset (lift history re-judged), not-a-reset removes an earlier note-based reset, duplicate reset same day stored once, extra session deleted, setup change reverted
- [ ] Tests green

Spec: `.scratch/coach-control/spec.md`.
