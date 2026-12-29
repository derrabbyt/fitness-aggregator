# 01: Package skeleton, schema, data migration, test harness

Status: ready-for-agent

Blocked by: None

Spec: ../spec.md

## What to build

New package `coach/src/fa_coach2/` in the existing `coach/` uv project (own entry point `fa-coach2`), with:
- A small SQLite schema (plain `migrations/NN_*.sql`): synced history (mfp_days incl. run_steps_removed, mfp_exercises, weigh_ins, lift_sessions/exercises/sets), profile, notes, training_plan (one text row, versioned), phases, targets (versioned, with valid_from), activities (reported, kcal), measurements (waist, body fat), photos, proposals (id, text, changes JSON, calculation JSON, status, created/decided), changes (history: what, before, after, why, source), messages (full agent history: role, content blocks JSON, tokens), summary, sync_state, alerts.
- `migrate_from_v1(old_db, new_db)`: copies everything that stays from the old coach.db (spec "Data"), converts the training plan JSON into plain text, context notes into notes, the active phase and its targets. Idempotent; never writes the old db.
- Test harness: fake api, fake model (scripted replies incl. tool calls), fixed clock, in-memory db. Mirrors the old `tests/fakes.py` idea, nothing more.
- Settings from env (model, history budget, times), same names as v1 where they exist.

## Done when

- [ ] Schema + migration from a copy of the real coach.db (anonymised fixture or generated), tests green
- [ ] `docker compose run --rm test` runs the v2 tests in under 30 s
