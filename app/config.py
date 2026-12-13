"""Settings from environment variables (12-factor). See .env.example."""
from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "NOC Alarm Service"
    database_url: str = "sqlite:///./noc.db"  # docker-compose sets PostgreSQL
    secret_key: str = Field(min_length=32)
    access_token_minutes: int = Field(default=15, gt=0, le=1440)
    jwt_algorithm: str = "HS256"
    max_page_size: int = Field(default=200, ge=1, le=1000)

    @field_validator("secret_key")
    @classmethod
    def reject_placeholder_secret(cls, value: str) -> str:
        if value.startswith("REPLACE_") or value == "change-me-in-env":
            raise ValueError("SECRET_KEY must be replaced with a unique random secret.")
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
