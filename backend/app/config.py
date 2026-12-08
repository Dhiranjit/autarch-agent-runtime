"""Application configuration using pydantic-settings."""

from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parent.parent

class Settings(BaseSettings):
    database_url: str = "sqlite+aiosqlite:///autarch.db"
    memory_dir: Path = BASE_DIR / "memory"
    base_url: str = "https://openrouter.ai/api/v1"
    open_router_api_key: str
    model: str
    environment: str = "development"
    timezone: str = "UTC"
    scheduler_poll_seconds: int = 15
    
    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        extra="ignore",
    )

settings = Settings()