# 07: Voice notes for the coach

**What to build:** `telegram_adapter.py`: a VOICE/AUDIO handler downloads the note, transcribes with the same `whisper-cli` and model as the food bot (same image), and passes the text to `on_text`; the reply starts with a one-line quote of what it heard when it acts on it. Transcription behind a small port so tests use a fake; keep the bot's and coach's dependencies apart (copy the small helper if sharing would couple them).

**Blocked by:** None

**Status:** ready-for-agent

- [x] Test: a fake transcriber feeds the text handler; a failed transcription says so
- [x] README env vars (WHISPER_CLI/WHISPER_MODEL for the coach)
- [x] Tests green

Spec: `.scratch/coach-control/spec.md`.

## Comments

- **Port and seam:** `Transcriber` in `ports.py` (`async transcribe(audio) -> str`, "" = nothing understood,
  raises on failure), injected as `Coach(transcriber=...)`. The core got `on_voice(audio)`: it transcribes,
  then calls `on_message` with the one-line transcript, so tests drive it through the Coach seam with
  `FakeTranscriber` (`coach/tests/test_voice.py`). The adapter only downloads the note (`msg.voice or
  msg.audio`) and calls `coach.on_voice` under its lock (the note keeps its place in line; it holds the lock
  for the few seconds whisper takes).
- **The quote:** `🎤 "<transcript>"` goes on the first line of the first message the reply sends (one
  message, not two), via a small outbox wrapper for the duration of the call. Edits aren't prefixed; if a
  handler sends nothing, no quote is sent. The model sees the transcript as plain typed text (no
  "voice note" marker), and the chat history stores it the same way.
- **Failures:** a transcription error says "🎤 I couldn't transcribe that voice note. Please type it
  instead." (logged); an empty transcript "🎤 I couldn't understand that voice note." (as the food bot); a
  coach without a transcriber declines.
- **Shared code:** copied, not shared: `coach/src/fa_coach/transcribe.py` (`WhisperTranscriber`) is the bot's
  `transcribe` + `_run` (ffmpeg → 16 kHz wav → `whisper-cli -l auto`), plus killing the process on timeout.
  `WHISPER_CLI` / `WHISPER_MODEL` are read in `config.Settings` with the bot's defaults; compose needs no
  change. Smoke-checked in the image: a 2 s tone came back as "(BEEPING)", non-audio raised.
