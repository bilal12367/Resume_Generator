from typing import Optional
from pathlib import Path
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
    Path("volt/web_crawler_project/.env"),
]


class SiliconflowConfig(BaseSettings):
    """Configuration for SiliconFlow LLM API integration."""
    model_config = SettingsConfigDict(
        env_file=_ENV_FILES,
        env_file_encoding="utf-8",
        extra="ignore"
    )

    SILICONFLOW_API_KEY: str = Field(
        default="",
        description="SiliconFlow API authentication key"
    )
    SILICONFLOW_MODEL_ID: str = Field(
        default="deepseek-ai/DeepSeek-V3.2",
        description="Target model identifier"
    )
    SILICONFLOW_MODEL_QWEN: str = Field(
        default="Qwen/Qwen3-8B",
        description="Target Small model identifier"
    )
    SILICONFLOW_BASE_URL: str = Field(
        default="https://api.siliconflow.com/v1",
        description="SiliconFlow OpenAI-compatible API base URL"
    )
    SILICONFLOW_SMALL_MODEL: str = Field(
        default='Qwen/Qwen3.5-9B',
        description="Small Model for summarization"
    )


