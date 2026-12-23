"""
app/config.py

Loads all configuration from environment variables (via .env locally).
Centralising config here means no module has to import os.environ directly.
"""

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """All settings are read from environment variables or .env file."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Database
    DATABASE_URL: str = Field(
        default="postgresql+asyncpg://pharmacy:pharmacy@localhost:5432/pharmacy_db"
    )

    # Gemini
    GEMINI_API_KEY: str = Field(default="")
    GEMINI_MODEL: str = Field(default="gemini-1.5-flash")

    # App
    LOG_LEVEL: str = Field(default="INFO")
    ENVIRONMENT: str = Field(default="development")

    # Return windows: "Distributor Name:days,..." parsed at startup
    RETURN_WINDOWS: str = Field(
        default=(
            "Metro Drug House:30,"
            "Sharma Pharma Distributors:45,"
            "Green Cross Wholesale:30,"
            "Delta Medico Agencies:60,"
            "Royal Health Suppliers:21"
        )
    )

    @property
    def return_window_map(self) -> dict[str, int]:
        """Parse RETURN_WINDOWS into {distributor_name: days}."""
        result = {}
        for pair in self.RETURN_WINDOWS.split(","):
            pair = pair.strip()
            if ":" in pair:
                name, days = pair.rsplit(":", 1)
                result[name.strip()] = int(days.strip())
        return result


@lru_cache
def get_settings() -> Settings:
    """Cached so the .env file is read only once per process."""
    return Settings()


# Module-level alias used as `from app.config import settings`
settings: Settings = get_settings()
