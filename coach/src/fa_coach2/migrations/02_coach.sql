-- What the user and the coach keep: profile, notes, training plan, phases,
-- targets, reported activities, measurements, photos.

-- Short facts about the user (age, height, preferences), key -> value.
CREATE TABLE profile (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- The user's lasting notes ("remember that ..."), always in the prompt.
CREATE TABLE notes (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    text       TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- The training plan as plain text, a rough weekly outline. Every edit adds a
-- row; the newest row is the plan.
CREATE TABLE training_plan (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    text       TEXT NOT NULL,
    created_at TEXT NOT NULL
);

-- Phases. end_date is the last day; NULL while the phase runs (at most one).
CREATE TABLE phases (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    kind              TEXT NOT NULL CHECK (kind IN ('cut', 'reverse_bulk', 'bulk', 'maintenance')),
    start_date        TEXT NOT NULL,
    end_date          TEXT,
    goal_rate_kg_week REAL,  -- planned weight change per week (negative = loss)
    note              TEXT,  -- anything else about the phase, in words
    created_at        TEXT NOT NULL
);
CREATE UNIQUE INDEX phases_one_running ON phases ((end_date IS NULL)) WHERE end_date IS NULL;

-- Target settings, one row per change; a day uses the newest row with
-- valid_from <= that day. Day target = base_kcal + k x (steps - step_goal)
-- + lifting_kcal per Hevy session + run kcal + reported activities, with
-- k = kcal_per_step_at_70kg x weight / 70.
CREATE TABLE targets (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    valid_from            TEXT NOT NULL,
    base_kcal             REAL NOT NULL,  -- a rest day at the step goal (= the MFP goal)
    protein_g_per_kg      REAL NOT NULL,
    fat_g_per_kg          REAL NOT NULL,
    step_goal             INTEGER NOT NULL DEFAULT 10000,
    lifting_kcal          REAL NOT NULL DEFAULT 250,
    kcal_per_step_at_70kg REAL NOT NULL DEFAULT 0.03,  -- v1's 0.04 x 75 % counted
    created_at            TEXT NOT NULL
);
CREATE INDEX targets_valid_from ON targets (valid_from, id);

-- Activities outside Hevy and Strava the user reported, with their kcal.
CREATE TABLE activities (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    date       TEXT NOT NULL,
    name       TEXT NOT NULL,
    kcal       REAL NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX activities_date ON activities (date);

-- Body measurements: waist (cm) and body fat (%), the user's or an estimate.
CREATE TABLE measurements (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    date       TEXT NOT NULL,
    kind       TEXT NOT NULL CHECK (kind IN ('waist_cm', 'body_fat_pct')),
    value      REAL NOT NULL,
    source     TEXT NOT NULL DEFAULT 'user' CHECK (source IN ('user', 'estimate')),
    created_at TEXT NOT NULL
);
CREATE INDEX measurements_date ON measurements (kind, date);

-- Progress photos; `path` is relative to the coach's state dir (photos/<date>/<n>.jpg).
CREATE TABLE photos (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    date        TEXT NOT NULL,
    path        TEXT NOT NULL UNIQUE,
    caption     TEXT,
    received_at TEXT NOT NULL
);
CREATE INDEX photos_date ON photos (date);
