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
