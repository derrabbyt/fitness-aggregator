-- Scheduled messages that ran, one row per slot (e.g. 'daily:2026-12-07',
-- 'weekly:2026-12-06'), so each runs once even across restarts.
CREATE TABLE schedule_runs (
    slot TEXT PRIMARY KEY,
    at   TEXT NOT NULL
);
