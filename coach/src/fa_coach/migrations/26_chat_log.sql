-- The full chat log (coach-control ticket 08): every message the user sends
-- (commands, free text, voice transcripts) and every message the coach sends
-- (replies, its own messages, answers to taps; not edits), never trimmed, for
-- audits. Written by fa_coach/chat_log.py from the core;
-- not shown on the web. The model's short window stays in chat_history.
CREATE TABLE chat_log (
    id   INTEGER PRIMARY KEY AUTOINCREMENT,
    at   TEXT NOT NULL,  -- a reply: when the user's message came in; else when it was sent (local, with offset)
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    text TEXT NOT NULL
);
