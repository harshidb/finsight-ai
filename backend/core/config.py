"""Settings from environment variables / .env. Secrets are SecretStr so they never print."""

from functools import lru_cache
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_MODELS = {"ollama": "qwen2.5:7b", "gemini": "gemini-2.5-flash", "anthropic": "claude-sonnet-5-6"}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    sec_user_agent: SecretStr = SecretStr("")
    finnhub_api_key: SecretStr = SecretStr("")
    fred_api_key: SecretStr = SecretStr("")
    alpha_vantage_api_key: SecretStr = SecretStr("")
    enable_yfinance: bool = False

    llm_provider: Literal["ollama", "gemini", "anthropic"] = "ollama"
    llm_model: str = ""
    ollama_base_url: str = "http://localhost:11434"
    gemini_api_key: SecretStr = SecretStr("")
    anthropic_api_key: SecretStr = SecretStr("")
    llm_timeout: float = 300

    enable_vector_retrieval: bool = False
    embedding_model: str = "nomic-embed-text"

    database_url: str = "sqlite:///./finsight.db"
    agent_timeout: float = 900
    log_level: str = "INFO"

    @property
    def model_name(self) -> str:
        return self.llm_model or DEFAULT_MODELS[self.llm_provider]

    @property
    def sec_configured(self) -> bool:
        value = self.sec_user_agent.get_secret_value()
        return "@" in value and "example.com" not in value

    def secrets(self) -> list[str]:
        """Values that must never reach logs or error messages."""
        values = [v.get_secret_value() for v in vars(self).values() if isinstance(v, SecretStr)]
        ua = self.sec_user_agent.get_secret_value()
        values += [part for part in ua.split() if "@" in part]
        return [v for v in values if len(v) >= 4]


@lru_cache
def get_settings() -> Settings:
    return Settings()
