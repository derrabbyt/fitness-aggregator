"""Settings from the environment (docker-compose.yml passes them from .env).
Same variable names as v1 where they exist."""

import datetime
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]  # coach/
STATE = Path(os.environ.get("FA_STATE_DIR", PROJECT.parent / "state"))


@dataclass(frozen=True)
class Settings:
    telegram_token: str
    allowed_user_id: int
    api_url: str = "http://127.0.0.1:8000"
    tools_url: str = "http://127.0.0.1:8001"
    model: str = "claude-opus-5-5"
    anthropic_api_key: str | None = None
    anthropic_base_url: str | None = None
    state_dir: Path = STATE / "coach"
    history_tokens: int = 60_000  # replayed history before older turns are summarised
    daily_time: datetime.time = datetime.time(20, 30)
    weekly: str = "sun 18:00"  # weekly check-in: weekday and time
    web_host: str = "0.0.0.0"
    web_port: int = 8002
    whisper_cli: str = "whisper-cli"
    whisper_model: str = "/usr/local/share/whisper-cpp/models/ggml-small.bin"

    @property
    def db_path(self) -> Path:
        return self.state_dir / "coach2.db"

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> "Settings":
        for key in ("COACH_TELEGRAM_BOT_TOKEN", "TELEGRAM_ALLOWED_USER_ID"):
            if not env.get(key):
                raise SystemExit(f"fa-coach2: {key} is not set (.env)")
        return cls(
            telegram_token=env["COACH_TELEGRAM_BOT_TOKEN"],
            allowed_user_id=int(env["TELEGRAM_ALLOWED_USER_ID"]),
            api_url=env.get("FA_API_URL") or cls.api_url,
            tools_url=env.get("FA_TOOLS_URL") or cls.tools_url,
            model=env.get("COACH_MODEL") or cls.model,
            # The coach's own endpoint and key, else the shared ones.
            anthropic_api_key=env.get("COACH_ANTHROPIC_API_KEY") or env.get("ANTHROPIC_API_KEY") or None,
            anthropic_base_url=env.get("COACH_ANTHROPIC_BASE_URL") or env.get("ANTHROPIC_BASE_URL") or None,
            state_dir=STATE / "coach",
            history_tokens=int(env.get("COACH_HISTORY_TOKENS") or cls.history_tokens),
            daily_time=datetime.time.fromisoformat(env.get("COACH_DAILY_TIME") or "20:30"),
            weekly=env.get("COACH_WEEKLY") or cls.weekly,
            web_host=env.get("COACH_HTTP_HOST") or cls.web_host,
            web_port=int(env.get("COACH_HTTP_PORT") or cls.web_port),
            whisper_cli=env.get("WHISPER_CLI") or cls.whisper_cli,
            whisper_model=env.get("WHISPER_MODEL") or cls.whisper_model,
        )
