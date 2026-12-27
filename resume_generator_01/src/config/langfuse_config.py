from pathlib import Path
from typing import Optional

from langfuse import Langfuse
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# Determine possible .env file locations
_CURRENT_DIR = Path(__file__).resolve().parent
_SRC_DIR = _CURRENT_DIR.parent
_PROJECT_DIR = _SRC_DIR.parent
_ENV_FILES = [
    _PROJECT_DIR / ".env",
    _SRC_DIR / ".env",
    Path(".env"),
]


class LangfuseConfig(BaseSettings):
    """Configuration for Langfuse observability integration."""

    model_config = SettingsConfigDict(
        env_file=_ENV_FILES,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    LANGFUSE_ENABLED: bool = Field(
        default=True,
        description="Whether Langfuse tracing is enabled",
    )
    LANGFUSE_PUBLIC_KEY: str = Field(
        default="",
        description="Langfuse project public key (pk-lf-...)",
    )
    LANGFUSE_SECRET_KEY: str = Field(
        default="",
        description="Langfuse project secret key (sk-lf-...)",
    )
    LANGFUSE_HOST: str = Field(
        default="",
        description="Langfuse server host URL",
    )
    LANGFUSE_BASE_URL: str = Field(
        default="",
        description="Fallback Langfuse base URL if LANGFUSE_HOST is unset",
    )

    @property
    def host(self) -> str:
        """Returns the resolved Langfuse server URL."""
        return (
            self.LANGFUSE_HOST.strip()
            or self.LANGFUSE_BASE_URL.strip()
            or "http://localhost:3000"
        )

    @property
    def is_enabled(self) -> bool:
        """Returns True when Langfuse is enabled and both keys are configured."""
        return bool(
            self.LANGFUSE_ENABLED
            and self.LANGFUSE_PUBLIC_KEY.strip()
            and self.LANGFUSE_SECRET_KEY.strip()
        )


def get_langfuse_client(config: Optional[LangfuseConfig] = None) -> Langfuse:
    """Returns a configured Langfuse client for fetching prompts and tracing."""
    cfg = config or LangfuseConfig()
    if not (cfg.LANGFUSE_PUBLIC_KEY.strip() and cfg.LANGFUSE_SECRET_KEY.strip()):
        raise ValueError(
            "LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY must be configured in .env or environment variables."
        )
    return Langfuse(
        public_key=cfg.LANGFUSE_PUBLIC_KEY.strip(),
        secret_key=cfg.LANGFUSE_SECRET_KEY.strip(),
        host=cfg.host,
    )
