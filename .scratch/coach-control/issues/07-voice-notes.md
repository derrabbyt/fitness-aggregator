# 07: Voice notes for the coach

**What to build:** `telegram_adapter.py`: a VOICE/AUDIO handler downloads the note, transcribes with the same `whisper-cli` and model as the food bot (same image), and passes the text to `on_text`; the reply starts with a one-line quote of what it heard when it acts on it. Transcription behind a small port so tests use a fake; keep the bot's and coach's dependencies apart (copy the small helper if sharing would couple them).

**Blocked by:** None

**Status:** ready-for-agent

- [ ] Test: a fake transcriber feeds the text handler; a failed transcription says so
- [ ] README env vars (WHISPER_CLI/WHISPER_MODEL for the coach)
- [ ] Tests green

Spec: `.scratch/coach-control/spec.md`.
