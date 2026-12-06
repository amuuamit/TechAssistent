"""Centralised configuration. All secrets come from environment variables / .env."""
import os
from pathlib import Path
from urllib.parse import quote_plus

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


class Settings:
    def __init__(self) -> None:
        g = os.getenv
        self.app_name = "TechSolve AI"
        self.env = g("APP_ENV", "development")
        self.log_level = g("LOG_LEVEL", "INFO").upper()
        self.timezone = g("APP_TIMEZONE", "Asia/Kolkata")
        self.base_dir = BASE_DIR
        self.logs_dir = BASE_DIR / "logs"
        reports = Path(g("REPORTS_DIR", "reports"))
        self.reports_dir = reports if reports.is_absolute() else BASE_DIR / reports

        # Database
        self.db_host = g("DB_HOST", "localhost")
        self.db_port = _int("DB_PORT", 3306)
        self.db_user = g("DB_USER", "root")
        self.db_password = g("DB_PASSWORD", "")
        self.db_name = g("DB_NAME", "techsolve_ai")
        self.db_pool_size = _int("DB_POOL_SIZE", 5)
        self.db_max_overflow = _int("DB_MAX_OVERFLOW", 10)
        self._database_url = g("DATABASE_URL", "")

        # LLM
        self.llm_provider = g("LLM_PROVIDER", "openai").lower()
        self.openai_api_key = g("OPENAI_API_KEY", "")
        self.llm_model = g("LLM_MODEL", "gpt-4o-mini")
        self.llm_timeout = _int("LLM_TIMEOUT", 45)
        self.llm_max_retries = _int("LLM_MAX_RETRIES", 2)
        self.llm_max_tokens = _int("LLM_MAX_TOKENS", 2048)
        self.llm_history_messages = _int("LLM_HISTORY_MESSAGES", 12)

        # Security
        self.login_max_attempts = _int("LOGIN_MAX_ATTEMPTS", 5)
        self.login_window_seconds = _int("LOGIN_WINDOW_SECONDS", 300)

    @property
    def database_url(self) -> str:
        if self._database_url:
            return self._database_url
        return (
            f"mysql+pymysql://{quote_plus(self.db_user)}:{quote_plus(self.db_password)}"
            f"@{self.db_host}:{self.db_port}/{self.db_name}?charset=utf8mb4"
        )


settings = Settings()
