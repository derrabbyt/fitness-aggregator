"""Voice notes to text with whisper.cpp: the real `Transcriber` port.

The same `whisper-cli` and model as the food bot (both are in the image). A
small copy of `fa_bot.main.transcribe` rather than a shared module, so the
bot's and the coach's uv projects stay apart.
"""

import asyncio
import os
import tempfile
from pathlib import Path

TIMEOUT_SECONDS = 180


class WhisperTranscriber:
    def __init__(self, cli: str, model: str):
        self.cli = cli
        self.model = model

    async def transcribe(self, audio: bytes) -> str:
        """ogg/opus (or anything ffmpeg reads) -> 16 kHz mono wav -> text,
        language auto-detected."""
        with tempfile.TemporaryDirectory() as tmp:
            src, wav = Path(tmp) / "in", Path(tmp) / "in.wav"
            src.write_bytes(audio)
            await _run("ffmpeg", "-nostdin", "-loglevel", "error", "-i", str(src), "-ar", "16000", "-ac", "1", str(wav))
            out = await _run(
                self.cli, "-m", self.model, "-l", "auto", "-nt", "-np", "-t", str(os.cpu_count() or 4), "-f", str(wav)
            )
        return " ".join(out.split())


async def _run(*cmd: str) -> str:
    proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=TIMEOUT_SECONDS)
    except TimeoutError:
        proc.kill()
        await proc.wait()
        raise
    if proc.returncode != 0:
        raise RuntimeError(f"{Path(cmd[0]).name} failed: {stderr.decode(errors='replace').strip()[-300:]}")
    return stdout.decode(errors="replace")
