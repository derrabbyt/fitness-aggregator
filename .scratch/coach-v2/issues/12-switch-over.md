# 12: Switch over, prune

Status: ready-for-agent

Blocked by: 02, 06, 07, 08, 09, 10, 11

Spec: ../spec.md

## What to build

No shadow run (user's decision, 2026-12-29: use the existing bot token). Compose: the `coach` service runs `fa-coach2` with a fresh `state/coach/coach2.db` migrated from a backup copy of coach.db; v1 stops, its coach.db stays untouched as the fallback. Rollback = point the service back at `fa-coach` and redeploy. After a week of v2: delete `fa_coach`, `coach-skills`, the old tests, old `.scratch/coach*` specs and outdated ADRs; update README, CLAUDE.md, GLOSSARY.

## Done when

- [ ] First days on v2 checked with the user
- [ ] Deploy via scripts/deploy.sh; rollback = switch the service back
- [ ] Repo pruned, docs updated

## Notes from earlier tickets

- Copy the live coach.db with SQLite's backup (`sqlite3 coach.db ".backup copy.db"` or Python's `Connection.backup`), never `cat`/`cp` alone: the db runs in WAL mode and recent changes sit in `coach.db-wal` (ticket 01's copy missed migration 27 that way).
- `migrate_from_v1` runs once per v2 db (a `changes` row with source `migration` marks it).
- Notes after the migration (user, 2026-12-29): drop "yesterday", "increase calories by 150", both knee notes and the skipped-wrestling note; merge the two scale notes into "From 2026-12-18: weighing on a different scale for a few weeks; reads at least ~500 g lighter (no direct comparison)."; keep the overhead-triceps note. The user doesn't wrestle any more (reports any session as an activity). Result: triceps, scale, plus the migration's two data notes (Christmas, December steps).
- The Angular pages on coach-v2 (Training, Setup without Exercises, later Week/Setup) speak v2's JSON: never deploy coach-v2's web to the live server before v2 serves /api/coach/*. The shadow run uses v2's own HTTP port, not the live page.
