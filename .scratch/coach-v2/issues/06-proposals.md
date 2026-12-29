# 06: Proposals and approval

Status: ready-for-agent

Blocked by: 05

Spec: ../spec.md

## What to build

A proposal is sent as a Telegram message with an optional ✅ Apply button. Approval: the button, or the user's reply in chat (the model reads the reply in context and calls `approve(proposal_id, changes?)` for "yes" / "do it" / "ok but 100 less"); a direct instruction ("set my base to 2,400") is its own approval. Applying goes through ticket 03's setters (targets, phase, MFP goal), records the change, marks the proposal approved/declined/superseded. One apply per proposal (claim before applying).

## Done when

- [ ] Tests: button applies once (double tap), reply with a modification applies the modified change, decline, superseded by a newer proposal

## Notes from earlier tickets

- `targets.set_targets` never touches MFP. After applying a change to base_kcal or the macros, call `mfp_goal.set_base_goal(db, api, now, proposal_id=...)` (writes once per targets row, key `targets:<id>`).
- Phase changes: `targets.set_phase` / `end_phase`; both log to `changes`.
