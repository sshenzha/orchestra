"""Settings from the environment and the project .env file."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_dotenv(path: Path = ROOT / ".env") -> None:
    """Read KEY=VALUE lines without overriding variables already set in the shell.

    A line with no '=' is taken as the PolyAI key, because the first .env in this
    repo held the bare key. Prefer `POLY_API_KEY=...`.
    """
    if not path.exists():
        return
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))
        else:
            os.environ.setdefault("POLY_API_KEY", line)


def _env(*names: str, default: str | None = None) -> str | None:
    for n in names:
        v = os.environ.get(n)
        if v:
            return v
    return default


@dataclass
class Settings:
    turingdb_host: str
    turingdb_port: int
    graph: str
    anthropic_api_key: str | None
    anthropic_model: str
    poly_api_key: str | None
    poly_realtime_url: str
    poly_outbound_token: str | None
    poly_outbound_host: str
    slack_bot_token: str | None
    slack_app_token: str | None
    slack_channel_id: str | None
    voice_party: str | None
    auto_approve_confidence: float = 0.85
    auto_approve_max_eur: float = 5000.0
    call_timeout_s: float = 120.0
    approval_timeout_s: float = 900.0
    company: str = "Norvane Chemicals"

    @property
    def has_claude(self) -> bool:
        return bool(self.anthropic_api_key)

    @property
    def has_poly(self) -> bool:
        return bool(self.poly_api_key)

    @property
    def has_slack(self) -> bool:
        return bool(self.slack_bot_token and self.slack_app_token and self.slack_channel_id)


def get_settings() -> Settings:
    load_dotenv()
    return Settings(
        turingdb_host=_env("TURINGDB_HOST", default="localhost"),
        turingdb_port=int(_env("TURINGDB_PORT", default="6666")),
        graph=_env("TURINGDB_GRAPH", default="petrochem_ops"),
        anthropic_api_key=_env("ANTHROPIC_API_KEY"),
        anthropic_model=_env("ANTHROPIC_MODEL", default="claude-sonnet-5-5"),
        poly_api_key=_env("POLY_API_KEY", "POLYAI_API_KEY"),
        # Keys from a regional Studio need that region's host, e.g. wss://api.us.poly.ai/v1/realtime
        poly_realtime_url=_env("POLY_REALTIME_URL", default="wss://api.studio.poly.ai/v1/realtime"),
        # Outbound phone calls are not self-serve: PolyAI must enable them and issue this token.
        poly_outbound_token=_env("POLYAI_OUTBOUND_TOKEN"),
        poly_outbound_host=_env("POLYAI_OUTBOUND_HOST", default="https://api.us-1.platform.polyai.app"),
        slack_bot_token=_env("SLACK_BOT_TOKEN"),
        slack_app_token=_env("SLACK_APP_TOKEN"),
        slack_channel_id=_env("SLACK_CHANNEL_ID"),
        # sid of the party to talk to live through the laptop mic, e.g. supplier:halvard
        voice_party=_env("RECOURSE_VOICE_PARTY"),
        auto_approve_confidence=float(_env("AUTO_APPROVE_CONFIDENCE", default="0.85")),
        auto_approve_max_eur=float(_env("AUTO_APPROVE_MAX_EUR", default="5000")),
        call_timeout_s=float(_env("CALL_TIMEOUT_S", default="120")),
    )
