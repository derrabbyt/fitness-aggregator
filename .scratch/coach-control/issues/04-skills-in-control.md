# 04: Skills: apply on a tap, undo, you choose, explain the math

**What to build:** coach-chat: CC-REQUEST = apply on a tap with advice; new CC-UNDO (every undo tool, no tap) and CC-YOU-CHOOSE (pick, record, say it's an estimate and why); CC-SETUP = any value any time. phase-start: prefill and suggest every value it can, "yes" accepts all shown, "you choose" picks and records. coach-core: a short "how code computes" section (maintenance all-in vs base, activity subtracted, steps part, MFP goal = rest-day target) so the model can explain. Out-of-scope rule unchanged. TOOLS.md and README rows.

**Blocked by:** 01, 02, 03, 05

**Status:** ready-for-agent

- [x] Skills validator green
- [x] Tests that cover tool lists/skill loading still green
- [x] Tests green

Spec: `.scratch/coach-control/spec.md`.

## Comments

Tests green (bot + coach 658). Tests: `coach/tests/test_skills_in_control.py`, through the Coach seam (a chat message's
model request: the tools the chat model gets) and `coach.skills` (the skill texts as
loaded). Chosen seams (no user to confirm them with): every tool CC-UNDO names is one the
chat model really gets (catches renames), every chat tool is in TOOLS.md, the new rule ids
exist (CC-UNDO, CC-YOU-CHOOSE, PS-YES, PS-YOU-CHOOSE) and coach-core has "How code
computes", and no skill keeps the old refusal phrases ("fixed for this phase", "only
through a proposal", "can't pick", "never fill a setup value with a guess").

- **coach-core:** CORE-AUTHORITY now "you advise, the user decides" (a card for calorie
  and target-moving setup changes). New CORE-USER-DECIDES: never refuse the user's own
  request about targets, setup or records; rules are advice in one line, then act; only
  arithmetic (carbs) is hard; out-of-scope stays one line; guardrails hard only on the
  coach's own decisions. CORE-NO-MATH lists where the model may estimate (session kcal,
  "you choose", the proposed maintenance), CORE-PARAMS allows a labelled suggestion. New
  section "How code computes": all-in vs base, activity taken off and added back per day,
  steps, surplus per phase, a day's target, MFP goal = rest day (lowest target, carbs
  checked there), macros, why the maintenance numbers differ. No numbers in it.
- **coach-chat:** a top paragraph on control. CC-REQUEST rewritten: the card in the same
  turn ("can I?" is answered with the card), any size any time, setup-type requests via
  `record_setup_value`, advice in one line without repeating the card's, options when no
  room, another phase via the start command. CC-SETUP rewritten: every value any time,
  direct vs card, ranges are advice, a judged maintenance via CC-YOU-CHOOSE. New CC-UNDO
  (reset, classification, pause, session, note, setup value incl. "as at phase start" →
  record the wanted value, plan, profile, approved calorie change → a card the other way,
  phase → CC-PHASE-UNDO) and CC-YOU-CHOOSE. CC-COUNTER, CC-RESET, CC-LIFTS,
  CC-SPORT-LOAD, CC-REJECT-REASON (the return rule binds only the coach's own proposals),
  CC-BODY-FAT (a corrected number replaces it) and CC-QUESTION adjusted.
- **phase-start:** PS-COLLECT → PS-SUGGEST (one compact list with a suggestion and source
  for every value: prefill, the maintenance proposal, the last phase, the phase's default,
  else "my estimate"; exercises classified before the reply), new PS-YES ("yes" records
  every value shown, with the user's changes), PS-YOU-CHOOSE, PS-SOURCES (replaces
  PS-NO-DEFAULTS: every suggestion names its source; nothing recorded the user hasn't
  seen), PS-ADVICE, PS-MAINTENANCE and PS-CHANGE-MIDWAY tidied. A cut's warning: the
  user's level stands.
- **Others:** phase-cut CUT-MINI (end date, early end, level/goal → card, calorie change
  is a request, all the user's call; no digits), CUT-WARN ("their level stands");
  phase-review PR-MAINTENANCE (the user's number → a card; name all-in vs base);
  weekly-report (a blocked weekly proposal: the user can still ask in chat); context-log
  CL-ACT (undo → CC-UNDO; a cut's goal or level and the time goal → `record_setup_value`
  instead of "mention at the next review").
- **TOOLS.md:** an "Undo" paragraph (every reverse), `record_setup_value` row mentions
  "yes" and "you choose". **READMEs:** coach-skills (split of responsibility: guardrails
  hard vs advice, the user in control, where the model may estimate; tree lines; chat
  memory ~20 messages / 3 days), repo README (a "You're in control" row in Coach; the MFP
  goal paragraph names setup changes).
- **Code:** only the `record_setup_value` tool description ("gives or accepts it, or asks
  you to choose it (then it's your estimate: say so and why)").

**Deviation / open question:** at phase *setup*, `record_setup_value` still refuses fat
outside `limits.fat_g_per_kg_start` and a week-1 increase outside its range (only the
mid-phase path treats them as advice, ticket 02). PS-ADVICE says so honestly (the tool
rejects; suggest the nearest value; after the start any value can be asked for with the
range as advice). Making setup accept them as advice too would be a small code change
(`validate_value(..., ranges=False)` at setup plus advice on the preview card), not done
here since this ticket is the skills.
