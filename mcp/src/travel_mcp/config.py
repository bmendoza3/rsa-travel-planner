from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=("../.env", ".env"), extra="ignore")

    backend_url: str = "http://localhost:8000"
    mcp_host: str = "127.0.0.1"
    mcp_port: int = 4020
    backend_timeout_seconds: float = 8.0
