# 08: Web: Home on v2 data

Status: ready-for-agent

Blocked by: 02, 03

Spec: ../spec.md

## What to build

Serve `/api/coach/home` (+ home/weight, home/steps, home/food) from v2 with the same JSON as v1, so the Home page doesn't change. Port the read-model code it needs (history, weight trend, week data). The banner shows open proposals and open alerts. HTTP adapter on :8002 as v1.

## Done when

- [ ] Tests: v1's Home view tests ported against v2 data, JSON shape unchanged

## Notes from earlier tickets

- Ticket 10: `views_training.lift()` raises `LookupError` for an unknown id: map it to 404 with the message.
