# 02: Sync and code alerts

Status: ready-for-agent

Blocked by: 01

Spec: ../spec.md

## What to build

Port the MFP and Hevy sync from v1 (`features/sync.py`, keep the chunking and recheck window) into v2's schema. Health steps come in through the api's sync as now.
Alerts by code, no model (spec Q19): MFP, Hevy or the health export not synced for 36 h, a sync erroring, the model failing (fed by ticket 04's loop). A plain Telegram message from the coach bot at most once a day per problem plus one on recovery; the open alerts are readable for the web banner.

## Done when

- [ ] Sync tests ported (ranges, recheck, failures)
- [ ] Alert tests: fires once a day, recovers once, model-failure alert without a model call
