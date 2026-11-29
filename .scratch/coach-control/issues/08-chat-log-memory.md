# 08: Full chat log and a longer memory

**What to build:** Migration `26_chat_log.sql`: `chat_log` keeps every user message and coach reply (chat and phase start), never trimmed. The model's window becomes ~20 turns from the last 3 days (`HISTORY_TURNS`, `HISTORY_MAX_AGE`). Not shown on the web.

**Blocked by:** None

**Status:** ready-for-agent

- [x] Tests: log keeps everything; window is 20 turns / 3 days
- [x] Tests green

Spec: `.scratch/coach-control/spec.md`.

## Comments

- **Where it's logged:** in the core, not per feature. `Coach.on_message` records the user's text and
  everything `coach.say()` sends while that message is handled is recorded as the reply
  (`fa_coach/chat_log.py`, `record` / `entries`). So chat, phase start (including its preview card's
  text), the other text handlers and slash commands with their replies are all in the log, and a voice
  transcript (ticket 07) is logged as the user's text as long as it goes through `on_message`. Messages
  the coach sends on its own (jobs) and button-tap answers aren't replies and aren't logged; edits
  aren't logged either. Each entry's `at` is when the user's message came in.
- **Window:** `chat_history` stays the model's window, now `HISTORY_TURNS = 20`,
  `HISTORY_MAX_AGE = 3 days` (still trimmed to 20 rows). Phase start keeps its own per-setup turns.
- README's coach "Memory" line updated. Nothing on the web.
