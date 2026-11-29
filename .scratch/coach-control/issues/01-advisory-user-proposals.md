# 01: Your requests: warn, apply on a tap

**What to build:** Proposals with source `user_request` / `user_counter` are never `blocked_by_guardrail`: violations are computed and stored as advice, the card lists them under "The coach advises against" and one tap applies. Weekly-decision and phase-review proposals still block. Only arithmetic stays hard: carbs >= 0 and a target > 0; when protein + fat exceed a target, the tool returns options (protein at its range's low end, fat at its floor, the largest change that fits) instead of an error, at phase start too (the aggressive-cut case).

**Blocked by:** None

**Status:** ready-for-agent

- [ ] Tests: a request breaking max change + lockout + confirmation opens a card with all three as advice, tap applies once; a weekly verdict's proposal still blocks; carbs < 0 returns options (chat and phase start)
- [ ] Card text + schema/web types if the proposal shape changes
- [ ] Tests green

Spec: `.scratch/coach-control/spec.md`.
