# 05: Agent tools

Status: ready-for-agent

Blocked by: 03, 04

Spec: ../spec.md

## What to build

- `query`: read-only SQL on the coach db and the step db, results capped.
- `python`: run a script in a subprocess (timeout, dbs read-only, pandas/numpy available), stdout/stderr capped.
- MFP and Hevy: every tool of the api's MCP server (writes included), with a wrapper refusing an identical write within 10 min.
- `note_add` / `note_edit` / `note_delete`, `training_plan_set`, `activity_log` (reported activity with kcal: applies directly), `profile_set`, `measurement_add`, `photo_*` as needed.
- `propose`: a change to targets, phase, step goal, lifting kcal or the MFP goal, with text and its calculation; never applies anything itself (ticket 06).

## Done when

- [ ] Tests per tool through the fake model
- [ ] The python tool can't write the dbs

## Notes from earlier tickets

- pandas and numpy aren't in coach/uv.lock yet: add them (`uv add`, see README Dependencies) and rebuild the v2 image.
- The MFP goal goes out as `api.call_tool("mfp", "fitness_set_goal", ...)` (ticket 03's mfp_goal.py). The api client's `call_tool` must send a write once and never retry it, and the 10-minute duplicate guard must not re-send it either. Don't give the model `fitness_set_goal` directly: goal changes go through proposals (ticket 06).
