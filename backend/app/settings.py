from pathlib import Path
from typing import Literal
from uuid import UUID

from pydantic import Field, HttpUrl, PostgresDsn, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL, make_url

BACKEND_DIR = Path(__file__).resolve().parents[1]
ThinkingLevel = Literal["default", "minimal", "low", "medium", "high", "xhigh"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(BACKEND_DIR.parent / ".env", BACKEND_DIR / ".env"),
        env_ignore_empty=True,
        extra="ignore",
        hide_input_in_errors=True,
    )

    database_url: PostgresDsn | None = Field(default=None, repr=False)
    pghost: str = "localhost"
    pgport: int = Field(default=5432, ge=1, le=65535)
    pguser: str = "arbio"
    pgpassword: SecretStr | None = None
    pgdatabase: str = "arbio"
    pgsslmode: str | None = None
    clickhouse_url: HttpUrl | None = Field(default=None, repr=False)
    organisation_id: UUID = UUID("7f3c2a10-5b8e-4c61-9d2f-0a1b2c3d4e5f")
    sim_mode: bool = False
    assignment_lesson_demo: bool = False
    assignment_lesson_min_stays: int = Field(default=3, ge=3)
    assignment_lesson_evidence_days: int = Field(default=180, ge=1)
    langfuse_public_key: SecretStr | None = None
    langfuse_secret_key: SecretStr | None = None
    langfuse_base_url: HttpUrl = HttpUrl("https://cloud.langfuse.com")
    langfuse_tracing_enabled: bool = True
    # Send prompts and model replies with each generation. Off: only metadata and token counts.
    langfuse_capture_content: bool = True

    # Identity and the three out-of-scope services (plan section 25).
    auth_mode: Literal["dev", "jwt"] = "dev"
    ui_staff_sub: str = "80204b2637f39f058f9823c3"
    auth_base_url: HttpUrl | None = None
    permission_base_url: HttpUrl | None = None
    notification_base_url: HttpUrl | None = None
    service_client_id: str | None = None
    service_client_secret: SecretStr | None = None
    webhook_secret: SecretStr | None = None

    # Credentials are stored encrypted with this key. Derived from a fixed dev value
    # when unset, which is acceptable only for the invented demo pack.
    credential_key: SecretStr | None = None

    # Models. Defaults can be overridden via environment; an empty tier or missing key
    # falls back to the offline policy.
    gemini_api_key: SecretStr | None = None
    llm_tier1_model: str | None = "gemini-4-hydrogen"
    llm_tier2_model: str | None = "gemini-4-neon"
    llm_tier3_model: str | None = "gemini-4-carbon"
    llm_enabled: bool = True
    llm_cache_mode: Literal["off", "record", "replay"] = "record"
    llm_seed: int = 42
    # How hard each tier thinks before it answers. Hidden thinking tokens are most of a
    # call's latency, so routine tiers think little; "default" leaves it to the model.
    llm_tier1_thinking: ThinkingLevel = "low"
    llm_tier2_thinking: ThinkingLevel = "low"
    llm_tier3_thinking: ThinkingLevel = "medium"
    # A provider call that takes longer than this is abandoned; the next tier up gets it.
    llm_timeout_seconds: float = Field(default=60.0, gt=0)
    # Inside a turn a call gets the time left in the turn, but at least this long.
    llm_min_call_seconds: float = Field(default=8.0, gt=0)
    # The first draft of a guest reply; a rewrite after failed checks uses tier 2.
    llm_reply_draft_tier: int = Field(default=1, ge=1, le=3)
    # One agent turn: model calls, and wall-clock seconds for the tool loop (not the reply).
    turn_model_calls: int = Field(default=5, ge=1, le=20)
    turn_seconds: float = Field(default=90.0, gt=0)
    # An assist turn only prepares suggestions for the person who leads: a smaller budget.
    assist_turn_model_calls: int = Field(default=3, ge=1, le=20)
    assist_turn_seconds: float = Field(default=45.0, gt=0)
    classify_min_confidence: float = Field(default=0.6, ge=0.0, le=1.0)
    # The deterministic policy that answers when no model is configured. Off means
    # "the model is switched off": nothing is drafted and deadlines are left to the checks.
    offline_policy: bool = True
    # A guest question on a disputed fact gets an answer promised this many minutes later.
    disputed_answer_minutes: int = Field(default=120, ge=5, le=1440)

    # The unanswered check wakes at most this many threads per sweep, most urgent first;
    # the rest wait for the next sweep. Keeps a backlog from swamping the workers. 0 = no cap.
    unanswered_wake_limit: int = Field(default=5, ge=0, le=500)
    workers_live: int = Field(default=3, ge=1, le=32)
    workers_background: int = Field(default=1, ge=1, le=16)

    gemini_live_transcribe_model: str | None = "gemini-3.5-transcribe-live"
    gemini_live_tts_model: str | None = "gemini-3.8-flash-lite-tts"
    gemini_transcribe_model: str | None = "gemini-4-hydrogen"
    gemini_tts_model: str | None = "gemini-3.8-flash-lite-tts"
    gemini_tts_voice: str = "Kore"

    tavily_api_key: SecretStr | None = None
    # Forecast source for the weather check: a fixed file for the simulated clock,
    # Open-Meteo (no key) for live runs, or off.
    weather_mode: Literal["fixture", "live", "off"] = "fixture"

    pack_path: Path = BACKEND_DIR / "data" / "pack"
    config_path: Path = BACKEND_DIR / "config"
    upload_dir: Path = BACKEND_DIR / ".uploads"
    run_background: bool = True
    clickhouse_enabled: bool = True

    def port_mode(self, port: Literal["auth", "permission", "notification"]) -> str:
        url = {
            "auth": self.auth_base_url,
            "permission": self.permission_base_url,
            "notification": self.notification_base_url,
        }[port]
        return "http" if url else "stub"

    @property
    def model_ids(self) -> dict[int, str | None]:
        return {1: self.llm_tier1_model, 2: self.llm_tier2_model, 3: self.llm_tier3_model}

    @property
    def thinking_levels(self) -> dict[int, str | None]:
        levels = {
            1: self.llm_tier1_thinking,
            2: self.llm_tier2_thinking,
            3: self.llm_tier3_thinking,
        }
        return {tier: None if level == "default" else level for tier, level in levels.items()}

    @property
    def async_database_url(self) -> URL:
        if self.database_url is not None:
            url = make_url(str(self.database_url))
            if url.drivername not in {"postgres", "postgresql", "postgresql+asyncpg"}:
                raise ValueError("DATABASE_URL must use PostgreSQL with asyncpg")
            if "sslmode" in url.query:
                ssl = url.query["sslmode"]
                url = url.difference_update_query(["sslmode"]).update_query_dict({"ssl": ssl})
            return url.set(drivername="postgresql+asyncpg")
        return URL.create(
            "postgresql+asyncpg",
            host=self.pghost,
            port=self.pgport,
            username=self.pguser,
            password=self.pgpassword.get_secret_value() if self.pgpassword else None,
            database=self.pgdatabase,
            query={"ssl": self.pgsslmode} if self.pgsslmode else {},
        )
