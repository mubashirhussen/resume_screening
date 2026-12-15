import os
from pathlib import Path
from typing import Any, List

from pydantic import field_validator

try:
    from pydantic_settings import BaseSettings, SettingsConfigDict
    HAS_PYDANTIC_SETTINGS = True
except ImportError:  # pragma: no cover
    from pydantic import BaseSettings
    HAS_PYDANTIC_SETTINGS = False


BACKEND_DIR = Path(__file__).resolve().parent.parent
WORKSPACE_DIR = BACKEND_DIR.parent.parent
IS_VERCEL = bool(os.environ.get("VERCEL") or os.environ.get("VERCEL_ENV"))
_VERCEL_HOST = (
    os.environ.get("VERCEL_PROJECT_PRODUCTION_URL")
    or os.environ.get("VERCEL_URL")
    or ""
).strip()
_DEFAULT_APP_BASE = f"https://{_VERCEL_HOST}" if (IS_VERCEL and _VERCEL_HOST) else "http://127.0.0.1:8001"


def _resolve_default_dataset() -> str:
    candidates = [
        WORKSPACE_DIR / "candidates_dataset_unique.csv",
        WORKSPACE_DIR / "candidates_dataset_clean.csv",
        BACKEND_DIR / "data" / "candidates_dataset_unique.csv",
    ]
    for path in candidates:
        if path.exists():
            return str(path)
    return str(WORKSPACE_DIR / "candidates_dataset_unique.csv")


class Settings(BaseSettings):
    APP_NAME: str = "Nexus Hire — AI Resume Screening API"
    DATABASE_URL: str = "sqlite:///./nexus_hire.db"
    POSTGRES_URL: str = ""
    SECRET_KEY: str = "dev-only-change-before-production"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 120
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    REMEMBER_ME_DAYS: int = 30
    REQUIRE_AUTH: bool = True
    COOKIE_SECURE: bool = IS_VERCEL
    DEBUG: bool = False

    @field_validator("DEBUG", mode="before")
    @classmethod
    def _coerce_debug_flag(cls, value: Any) -> bool:
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            normalized = value.strip().lower()
            if normalized in {"1", "true", "yes", "on", "debug"}:
                return True
            return False
        return bool(value)

    ALLOW_ORIGINS: List[str] = [
        "http://127.0.0.1:8001",
        "http://localhost:8001",
        "http://127.0.0.1:3000",
        "http://localhost:3000",
        "http://127.0.0.1:5173",
        "http://localhost:5173",
        _DEFAULT_APP_BASE,
    ]
    APP_BASE_URL: str = _DEFAULT_APP_BASE
    FRONTEND_BASE_URL: str = f"{_DEFAULT_APP_BASE}/dashboard"

    # SMTP Email Delivery Configuration
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM: str = ""
    SMTP_USE_TLS: bool = True
    EMAIL_TOKEN_EXPIRE_MINUTES: int = 30
    RESET_TOKEN_EXPIRE_MINUTES: int = 15

    # Official Google OAuth 2.0 / OIDC Configuration
    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = ""
    GOOGLE_REDIRECT_URI: str = f"{_DEFAULT_APP_BASE}/api/auth/google/callback"

    DATASET_PATH: str = _resolve_default_dataset()
    MODEL_CACHE_PATH: str = "/tmp/nexus_models.joblib" if IS_VERCEL else str(BACKEND_DIR / "data" / "nexus_models.joblib")
    SCREENING_DB_PATH: str = "/tmp/nexus_hire.db" if IS_VERCEL else str(BACKEND_DIR / "nexus_hire.db")
    KEYWORD_WEIGHT: float = 0.55
    SEMANTIC_WEIGHT: float = 0.45
    USE_SENTENCE_TRANSFORMERS: bool = True
    SENTENCE_MODEL_NAME: str = "all-MiniLM-L6-v2"
    MAX_PDF_SIZE_MB: int = 10

    def frontend_url(self, path: str) -> str:
        """Build a clean, extension-free frontend URL from FRONTEND_BASE_URL."""
        base = self.FRONTEND_BASE_URL.strip().rstrip("/")
        if base.endswith("/dashboard"):
            base = base[: -len("/dashboard")]
        clean_path = path.lstrip("/")
        return f"{base}/{clean_path}" if clean_path else base

    if HAS_PYDANTIC_SETTINGS:
        model_config = SettingsConfigDict(env_file=str(BACKEND_DIR / ".env"), extra="ignore")
    else:  # pragma: no cover
        class Config:
            env_file = str(BACKEND_DIR / ".env")
            extra = "ignore"


settings = Settings()
