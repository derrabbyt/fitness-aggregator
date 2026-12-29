-- Alerts sent by code (stale sync, sync errors, model failures). One row per
-- occurrence of a problem; at most one open row per key.
CREATE TABLE alerts (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    key          TEXT NOT NULL,  -- e.g. 'stale:mfp', 'sync:hevy', 'model'
    text         TEXT NOT NULL,
    opened_at    TEXT NOT NULL,
    last_sent_at TEXT,
    resolved_at  TEXT
);
CREATE UNIQUE INDEX alerts_open ON alerts (key) WHERE resolved_at IS NULL;
