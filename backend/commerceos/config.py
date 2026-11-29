from functools import lru_cache
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="COMMERCEOS_",
        env_file=".env",
        env_ignore_empty=True,
        extra="ignore",
    )

    environment: Literal["development", "test", "production"] = "development"
    database_url: str = "sqlite:///./commerceos.db"
    development_organization: str = "demo"
    development_user: str = "local-owner"
    openai_api_key: SecretStr | None = None
    openai_model: str = "gpt-5.5"
    auth_issuer: str | None = None
    auth_audience: str | None = None
    auth_jwks_url: str | None = None


@lru_cache
def get_settings() -> Settings:
    return Settings()
