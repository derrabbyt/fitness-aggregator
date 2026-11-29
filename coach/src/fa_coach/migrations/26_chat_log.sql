-- The full chat log (coach-control ticket 08): every message the user sends
-- (commands, free text, voice transcripts) and every reply the coach gives to
-- it, never trimmed, for audits. Written by fa_coach/chat_log.py from the core;
-- not shown on the web. The model's short window stays in chat_history.
CREATE TABLE chat_log (
    id   INTEGER PRIMARY KEY AUTOINCREMENT,
    at   TEXT NOT NULL,  -- when the user's message came in (local time, with offset)
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    text TEXT NOT NULL
);
