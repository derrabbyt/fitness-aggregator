# 08: Full chat log and a longer memory

**What to build:** Migration `26_chat_log.sql`: `chat_log` keeps every user message and coach reply (chat and phase start), never trimmed. The model's window becomes ~20 turns from the last 3 days (`HISTORY_TURNS`, `HISTORY_MAX_AGE`). Not shown on the web.

**Blocked by:** None

**Status:** ready-for-agent

- [x] Tests: log keeps everything; window is 20 turns / 3 days
- [x] Tests green

Spec: `.scratch/coach-control/spec.md`.

## Comments

- **Where it's logged:** in the core, not per feature. `Coach.on_message` records the user's text
  (commands, free text, and a voice transcript from ticket 07 as long as it goes through `on_message`);
  `Coach.say()` records every message the coach sends (`fa_coach/chat_log.py`, `record` / `entries`).
  Per the orchestrator, that includes the coach's own messages (jobs: recaps, feedback, check-ins,
  reviews, reminders, proposal and phase cards) and answers to button taps, not only replies. Edits
  aren't logged. A reply is stamped with the time of the user's message, anything else with its send
  time (`clock.now()`).
- **Window:** `chat_history` stays the model's window, now `HISTORY_TURNS = 20`,
  `HISTORY_MAX_AGE = 3 days` (still trimmed to 20 rows). Phase start keeps its own per-setup turns.
- README's coach "Memory" line updated. Nothing on the web.
