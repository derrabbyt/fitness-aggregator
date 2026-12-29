# 12: Shadow run, switch over, prune

Status: ready-for-agent

Blocked by: 02, 06, 07, 08, 09, 10, 11

Spec: ../spec.md

## What to build

Compose: `coach2` service on a second bot token (shadow) with a migrated copy of coach.db, alongside v1, for a few days. Then: v2 takes the real token and :8002, v1 stops; the old coach.db stays as a backup file. After a week of v2: delete `fa_coach`, `coach-skills`, the old tests, old `.scratch/coach*` specs and outdated ADRs; update README, CLAUDE.md, GLOSSARY.

## Done when

- [ ] Shadow run reviewed by the user
- [ ] Deploy via scripts/deploy.sh; rollback = switch the service back
- [ ] Repo pruned, docs updated

## Notes from earlier tickets

- Copy the live coach.db with SQLite's backup (`sqlite3 coach.db ".backup copy.db"` or Python's `Connection.backup`), never `cat`/`cp` alone: the db runs in WAL mode and recent changes sit in `coach.db-wal` (ticket 01's copy missed migration 27 that way).
- `migrate_from_v1` runs once per v2 db (a `changes` row with source `migration` marks it): the shadow run and the final switch each start from a fresh coach2.db.
- After the migration, delete or merge two weak notes from v1: "from 2026-12-18: yesterday" and "from 2026-12-19: increase calories by 150" (ask the user).
- The Angular pages on coach-v2 (Training, Setup without Exercises, later Week/Setup) speak v2's JSON: never deploy coach-v2's web to the live server before v2 serves /api/coach/*. The shadow run uses v2's own HTTP port, not the live page.
