from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


BACKEND_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_ROOT.parent
WORKSPACE_ROOT = BACKEND_ROOT


def _is_placeholder(val: str | None) -> bool:
    if not val:
        return True
    v = val.strip()
    return (
        not v
        or "<YOUR_" in v
        or "<URL_ENCODED" in v
        or "<pg-user>" in v
        or "<service-host>" in v
    )


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(str(REPO_ROOT / ".env"), str(BACKEND_ROOT / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Server
    port: int = 4000
    node_env: str = "development"
    cors_origin: str = "http://localhost:5173"
    upload_dir: str = "./.data/uploads"
    storage_backend: str = "auto"  # auto | postgres | memory

    # ClickHouse Managed Postgres 18/19 (OLTP)
    database_url: str = ""
    pgsslmode: str = "verify-full"
    pgsslrootcert: str = "./certs/clickhouse-pg-ca.pem"

    # ClickHouse Analytics (OLAP)
    clickhouse_url: str = "http://127.0.0.1:8123"
    clickhouse_user: str = "default"
    clickhouse_password: str = ""
    clickhouse_database: str = "default"

    # Google DeepMind (google-genai >= 3.5.0) — Speed + Frontier Quality model lineup
    gemini_api_key: str = ""
    gemini_agent_model: str = "gemini-4-hydrogen"
    gemini_reasoning_model: str = "gemini-4-neon"
    gemini_extractor_model: str = "gemini-3.5-flash-lite"
    gemini_decision_model: str = "gemini-decision-1"
    gemini_live_model: str = "gemini-3.8-live-extended-thinking"
    gemini_transcribe_model: str = "gemini-3.5-transcribe"
    gemini_live_transcribe_model: str = "gemini-3.5-transcribe-live"
    gemini_live_translate_model: str = "gemini-3.5-live-translate-preview"
    gemini_tts_model: str = "gemini-3.8-flash-tts"

    # Tavily
    tavily_api_key: str = ""

    # Aikido / Security
    aikido_token: str = ""
    aikido_block: bool = True
    aikido_api_key: str = ""

    # Optional pluggable adapters
    voice_provider: str = "gemini_live"
    phone_adapter: str = "browser_sim"
    gradium_api_key: str = ""
    stepup_auth_provider: str = "none"
    vonage_api_key: str = ""
    vonage_api_secret: str = ""
    vonage_application_id: str = ""
    vonage_private_key_path: str = ""

    @property
    def has_postgres(self) -> bool:
        if self.storage_backend == "memory":
            return False
        return not _is_placeholder(self.database_url)

    @property
    def has_clickhouse(self) -> bool:
        if self.storage_backend == "memory":
            return False
        return not _is_placeholder(self.clickhouse_url)

    @property
    def has_gemini(self) -> bool:
        return not _is_placeholder(self.gemini_api_key)

    @property
    def has_tavily(self) -> bool:
        return not _is_placeholder(self.tavily_api_key)

    @property
    def resolved_upload_dir(self) -> Path:
        p = Path(self.upload_dir)
        if not p.is_absolute():
            p = WORKSPACE_ROOT / p
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def resolved_pg_cert(self) -> Path:
        p = Path(self.pgsslrootcert)
        if not p.is_absolute():
            candidate = BACKEND_ROOT / p
            p = candidate if candidate.exists() else REPO_ROOT / p
        return p

    @property
    def data_dir(self) -> Path:
        local = BACKEND_ROOT / "arbio-bbh-2026" / "data"
        if local.exists():
            return local
        return REPO_ROOT / "arbio-bbh-2026" / "data"

    @property
    def cors_origins(self) -> list[str]:
        raw = [o.strip() for o in self.cors_origin.split(",") if o.strip()]
        defaults = [
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:3000",
            "http://127.0.0.1:3000",
        ]
        for d in defaults:
            if d not in raw:
                raw.append(d)
        return raw


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


def reset_settings_cache() -> None:
    get_settings.cache_clear()
