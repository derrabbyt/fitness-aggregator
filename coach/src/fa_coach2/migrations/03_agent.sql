-- The agent: its full history, the running summary, proposals and the change log.

-- Every message in the conversation as the Anthropic API takes it: `content`
-- is the JSON list of content blocks (text, tool_use, tool_result, image).
-- kind: 'chat' (the user wrote) or 'scheduled' (daily/weekly message).
-- Token counts are set on assistant rows.
CREATE TABLE messages (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    at                 TEXT NOT NULL,
    role               TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content            TEXT NOT NULL,
    kind               TEXT NOT NULL DEFAULT 'chat' CHECK (kind IN ('chat', 'scheduled')),
    input_tokens       INTEGER,
    output_tokens      INTEGER,
    cache_read_tokens  INTEGER,
    cache_write_tokens INTEGER
);

-- The running summary of older turns. The newest row is current; messages
-- up to `through_message_id` are folded into it and no longer replayed.
CREATE TABLE summary (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    text               TEXT NOT NULL,
    through_message_id INTEGER NOT NULL,
    created_at         TEXT NOT NULL
);

-- Changes the coach proposed. `changes`: JSON of what would be set (e.g.
-- {"targets": {"base_kcal": 2350}}); `calculation`: JSON of how it was worked
-- out (inputs, script, result). Decided once: open -> approved/declined/superseded.
CREATE TABLE proposals (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    text        TEXT NOT NULL,
    changes     TEXT NOT NULL,
    calculation TEXT,
    status      TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'approved', 'declined', 'superseded')),
    created_at  TEXT NOT NULL,
    decided_at  TEXT
);
CREATE INDEX proposals_status ON proposals (status);

-- History of changes to stored values (targets, phase, plan, notes, profile,
-- MFP goal, ...): before/after as JSON, why, and who made it.
CREATE TABLE changes (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    at          TEXT NOT NULL,
    what        TEXT NOT NULL,
    before      TEXT,
    after       TEXT,
    why         TEXT,
    source      TEXT NOT NULL CHECK (source IN ('user', 'coach', 'web', 'migration')),
    proposal_id INTEGER REFERENCES proposals (id)
);
CREATE INDEX changes_at ON changes (at);
