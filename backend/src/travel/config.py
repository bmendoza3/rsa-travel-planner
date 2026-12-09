from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=("../.env", ".env"), extra="ignore")

    database_url: str = "postgresql+psycopg://travel:travel@localhost:5433/travel"
    jwt_secret: str = ""
    jwt_ttl_seconds: int = 3600
    seed_password: str = "demo-password"  # noqa: S105  # documented demo fixture, not a secret
    provider_base_url: str = "http://localhost:4010/v1"
    provider_token: str = "travel-demo-token"  # noqa: S105  # public demo value from the contract
    provider_timeout_seconds: float = 5.0
    booking_max_attempts: int = 3
    booking_retry_backoff_seconds: float = 0.5
    booking_reconcile_min_age_seconds: int = 120
    worker_poll_seconds: float = 1.0
    reconcile_interval_seconds: float = 60.0
    sse_max_seconds: float = 300.0
    sse_poll_seconds: float = 0.5
    sse_heartbeat_seconds: float = 15.0
    llm_provider: str = "fake"
    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_model: str = ""
    llm_timeout_seconds: float = 30.0
    mcp_url: str = "http://localhost:4020/mcp"
    assistant_max_steps: int = 6
    assistant_rate_per_minute: int = 20
    storage_dir: str = "./storage"


@lru_cache
def get_settings() -> Settings:
    return Settings()
