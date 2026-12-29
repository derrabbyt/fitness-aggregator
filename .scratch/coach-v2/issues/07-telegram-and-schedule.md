# 07: Telegram adapter and schedule

Status: ready-for-agent

Blocked by: 04

Spec: ../spec.md

## What to build

Telegram: text, voice notes (port v1's whisper transcription), photos (stored, shown to the model), the ✅ button callback, /start only; only TELEGRAM_ALLOWED_USER_ID. Scheduler: daily message 20:30 and weekly check-in Sunday 18:00 (times are settings the coach can change), each syncs first; the daily message mentions stale data in one line. Port v1's quiet-hours/once-keys only if needed.

## Done when

- [ ] Tests: a scheduled run fires once per slot, survives a restart; voice and photo paths with fakes
