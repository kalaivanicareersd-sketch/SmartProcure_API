from functools import lru_cache

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    pghost: str = "localhost"
    pgport: int = 5432
    pgdatabase: str = "SmartProcure"
    pguser: str = "postgres"
    pgpassword: SecretStr = SecretStr("")
    db_schema: str = "public"
    db_pool_max_size: int = 10

    jwt_secret: SecretStr = Field(min_length=32)
    jwt_expire_minutes: int = 480

    cors_origins: str = "http://localhost:5173"

    parent_agent_url: str = ""
    redpanda_adp_token: SecretStr = SecretStr("")
    a2a_timeout_seconds: float = 120.0
    user_events_connect_url: str = "http://127.0.0.1:8010/events"

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
