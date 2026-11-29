# 08: Full chat log and a longer memory

**What to build:** Migration `26_chat_log.sql`: `chat_log` keeps every user message and coach reply (chat and phase start), never trimmed. The model's window becomes ~20 turns from the last 3 days (`HISTORY_TURNS`, `HISTORY_MAX_AGE`). Not shown on the web.

**Blocked by:** None

**Status:** ready-for-agent

- [ ] Tests: log keeps everything; window is 20 turns / 3 days
- [ ] Tests green

Spec: `.scratch/coach-control/spec.md`.
