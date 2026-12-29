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

    # Gemini (provisional configurable default — verify with live API key)
    GEMINI_API_KEY: str = Field(default="")
    GEMINI_MODEL: str = Field(default="gemini-3.8-flash")
    LLM_TIMEOUT_SECONDS: int = Field(default=30, ge=1, le=120)

    # Application
    LOG_LEVEL: str = Field(default="INFO")
    LOG_FORMAT: str = Field(default="json")  # json | text
    ENVIRONMENT: str = Field(default="development")  # development | test | production

    # Upload guardrails
    MAX_UPLOAD_MB: int = Field(default=10, ge=1, le=50)
    CONFIDENCE_THRESHOLD: float = Field(default=0.8, ge=0.0, le=1.0)
    MAX_LINE_TOTAL_RS: float = Field(default=500000.0, gt=0)

    # Owner authentication for sensitive actions (approve/reject/export, policy edits)
    OWNER_API_KEY: str = Field(default="")
    ALLOW_UNAUTHENTICATED_DEV: bool = Field(default=False)

    # Return windows: "Distributor Name:days,..." parsed at startup
    DEFAULT_RETURN_WINDOW_DAYS: int = Field(default=30, ge=1, le=365)
    RETURN_WINDOWS: str = Field(
        default=(
            "Metro Drug House:30,"
            "Sharma Pharma Distributors:45,"
            "Green Cross Wholesale:30,"
            "Delta Medico Agencies:60,"
            "Royal Health Suppliers:21"
        )
    )

    # Google Sheets integration (optional)
    GOOGLE_SHEETS_SPREADSHEET_ID: str = Field(default="")
    GOOGLE_SHEETS_WORKSHEET: str = Field(default="ReturnClaims")
    GOOGLE_SHEETS_ACCESS_TOKEN: str = Field(default="")
    GOOGLE_SHEETS_API_BASE: str = Field(default="https://sheets.googleapis.com/v4")
    GOOGLE_SHEETS_TIMEOUT_SECONDS: int = Field(default=15, ge=1, le=60)

    # Optional Gmail notification / draft integration
    GMAIL_ENABLED: bool = Field(default=False)
    GMAIL_ACCESS_TOKEN: str = Field(default="")
    GMAIL_SENDER: str = Field(default="")
    GMAIL_RECIPIENT: str = Field(default="")
    GMAIL_TIMEOUT_SECONDS: int = Field(default=15, ge=1, le=60)

    @property
    def is_production(self) -> bool:
        return self.ENVIRONMENT.strip().lower() == "production"

    @property
    def max_upload_bytes(self) -> int:
        return self.MAX_UPLOAD_MB * 1024 * 1024

    @property
    def return_window_map(self) -> dict[str, int]:
        """Parse RETURN_WINDOWS into {distributor_name: days}."""
        result: dict[str, int] = {}
        for pair in self.RETURN_WINDOWS.split(","):
            pair = pair.strip()
            if ":" in pair:
                name, days = pair.rsplit(":", 1)
                result[name.strip()] = int(days.strip())
        return result

    def validate_security_config(self) -> None:
        """Fail safely in production when required OWNER_API_KEY is missing."""
        if self.is_production and not self.OWNER_API_KEY.strip():
            raise RuntimeError(
                "OWNER_API_KEY must be set when ENVIRONMENT=production."
            )


@lru_cache
def get_settings() -> Settings:
    """Cached so the .env file is read only once per process."""
    return Settings()


# Module-level alias used as `from app.config import settings`
settings: Settings = get_settings()
