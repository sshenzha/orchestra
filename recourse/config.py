"""Settings from the environment and the project .env file."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_dotenv(path: Path = ROOT / ".env") -> None:
    """Read KEY=VALUE lines without overriding variables already set in the shell."""
    if not path.exists():
        return
    for raw in path.read_text().splitlines():
        line = raw.strip().removeprefix("export ").strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.split(" #", 1)[0].strip().strip('"').strip("'"))


def _env(*names: str, default: str | None = None) -> str | None:
    for n in names:
        v = os.environ.get(n)
        if v:
            return v
    return default


def _phones(raw: str | None) -> dict[str, str]:
    """RECOURSE_PHONES="supplier:halvard=+447700900001, carrier:2=+447700900002" (sids contain ':', so split on '=')."""
    out = {}
    for item in (raw or "").split(","):
        if "=" in item:
            sid, number = item.split("=", 1)
            out[sid.strip()] = number.strip().replace(" ", "")
    return out


def _https_base(realtime_url: str) -> str:
    """wss://api.uk.poly.ai/v1/realtime -> https://api.uk.poly.ai: the Agents API lives on the same regional host."""
    host = realtime_url.split("://", 1)[-1].split("/", 1)[0]
    return f"https://{host}"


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
    default_complaint: str = "CP-2602"
    # A proxy that speaks the Anthropic Messages API, such as LiteLLM.
    anthropic_base_url: str | None = None
    anthropic_auth_token: str | None = None
    # Real phone calls (PolyAI Agents API outbound). sid -> E.164 number; kept in .env, never in git.
    phones: dict[str, str] = field(default_factory=dict)
    poly_agent_id: str | None = None
    poly_agents_api_key: str | None = None
    poly_api_base: str = "https://api.studio.poly.ai"
    # Sandbox has no phone connections in PolyAI, so phone calls need pre-release or live.
    poly_environment: str = "pre-release"
    phone_call_timeout_s: float = 180.0
    phone_dry_run: bool = False
    webhook_key: str | None = None
    # Each TuringDB change adds tens of MB on disk and hundreds slow the graph down, so sweeps and rehearsals can turn it off.
    writeback: bool = True
    # Where people open the dashboard; Slack links to it.
    public_url: str = "http://localhost:8000"
    # Real calls through Twilio and scripts/twilio_bridge.py (docs/live-calls.md). party sid -> number.
    twilio_phones: dict[str, str] = field(default_factory=dict)
    twilio_sid: str | None = None
    twilio_token: str | None = None
    twilio_from: str | None = None
    twilio_public_url: str | None = None  # the tunnel Twilio reaches the bridge through
    twilio_bridge_url: str = "http://127.0.0.1:8010"
    twilio_api_base: str = "https://api.twilio.com"
    twilio_time_limit_s: float = 90.0

    @property
    def has_claude(self) -> bool:
        return bool(self.anthropic_api_key or self.anthropic_auth_token or self.anthropic_base_url)

    @property
    def has_phone(self) -> bool:
        return bool((self.poly_agent_id and self.poly_agents_api_key) or self.poly_outbound_token or self.phone_dry_run)

    @property
    def has_twilio(self) -> bool:
        return bool(self.twilio_phones and self.twilio_sid and self.twilio_token and self.twilio_from and self.twilio_public_url)

    @property
    def has_poly(self) -> bool:
        return bool(self.poly_api_key)

    @property
    def has_slack(self) -> bool:
        return bool(self.slack_bot_token and self.slack_app_token and self.slack_channel_id)


def get_settings() -> Settings:
    load_dotenv()
    realtime_url = _env("POLY_REALTIME_URL", default="wss://api.studio.poly.ai/v1/realtime")
    return Settings(
        turingdb_host=_env("TURINGDB_HOST", default="localhost"),
        turingdb_port=int(_env("TURINGDB_PORT", default="6666")),
        graph=_env("TURINGDB_GRAPH", default="petrochem_ops"),
        anthropic_api_key=_env("ANTHROPIC_API_KEY"),
        anthropic_model=_env("ANTHROPIC_MODEL", default="claude-sonnet-5-5"),
        poly_api_key=_env("POLY_API_KEY", "POLYAI_API_KEY"),
        # Keys from a regional Studio need that region's host, e.g. wss://api.us.poly.ai/v1/realtime
        poly_realtime_url=realtime_url,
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
        approval_timeout_s=float(_env("APPROVAL_TIMEOUT_S", default="900")),
        default_complaint=_env("RECOURSE_DEFAULT_COMPLAINT", default="CP-2602"),
        anthropic_base_url=_env("ANTHROPIC_BASE_URL"),
        anthropic_auth_token=_env("ANTHROPIC_AUTH_TOKEN"),
        phones=_phones(_env("RECOURSE_PHONES")),
        poly_agent_id=_env("POLY_AGENT_ID"),
        poly_agents_api_key=_env("POLY_AGENTS_API_KEY", "POLY_API_KEY", "POLYAI_API_KEY"),
        poly_api_base=_env("POLY_API_BASE", default=_https_base(realtime_url)),
        poly_environment=_env("POLY_ENVIRONMENT", default="pre-release"),
        phone_call_timeout_s=float(_env("PHONE_CALL_TIMEOUT_S", default="180")),
        phone_dry_run=_env("RECOURSE_PHONE_DRY_RUN", default="0") not in ("0", "false", "no", ""),
        webhook_key=_env("RECOURSE_WEBHOOK_KEY"),
        writeback=_env("RECOURSE_WRITEBACK", default="1") not in ("0", "false", "no", ""),
        public_url=_env("RECOURSE_PUBLIC_URL", default="http://localhost:8000").rstrip("/"),
        twilio_phones=_twilio_phones(),
        twilio_sid=_env("TWILIO_ACCOUNT_SID"),
        twilio_token=_env("TWILIO_AUTH_TOKEN"),
        twilio_from=_env("TWILIO_FROM_NUMBER"),
        twilio_public_url=(_env("TWILIO_PUBLIC_URL") or "").rstrip("/") or None,
        twilio_bridge_url=_env("TWILIO_BRIDGE_URL", default="http://127.0.0.1:8010").rstrip("/"),
        twilio_api_base=_env("TWILIO_API_BASE", default="https://api.twilio.com").rstrip("/"),
        twilio_time_limit_s=float(_env("TWILIO_TIME_LIMIT_S", default="90")),
    )


def _twilio_phones() -> dict[str, str]:
    """RECOURSE_TWILIO=1 puts CP-2602's supplier and haulier on real phones; the bridge's questions are written for them."""
    if _env("RECOURSE_TWILIO", default="0") in ("0", "false", "no", ""):
        return {}
    numbers = {"supplier:halvard": _env("SUPPLIER_PHONE"), "carrier:2": _env("HAULIER_PHONE")}
    return {sid: n.replace(" ", "") for sid, n in numbers.items() if n}
