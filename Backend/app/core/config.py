from pydantic_settings import BaseSettings
from typing import Optional
from pydantic import model_validator
import secrets
import warnings
from urllib.parse import urlparse


class Settings(BaseSettings):
    APP_NAME: str = "Skillo"
    APP_VERSION: str = "1.0.0"
    APP_DESCRIPTION: str = "Offline-First AI Exam Platform"
    DEBUG: bool = False

    DATABASE_URL: str = "sqlite:///./skillo.db"
    DATABASE_ECHO: bool = False

    SECRET_KEY: str = ""
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    REMEMBER_ME_TOKEN_EXPIRE_DAYS: int = 30

    CORS_ORIGINS: list[str] = ["http://localhost:5173", "http://localhost:3000"]

    COOKIE_SECURE: bool = False  # always on when FRONTEND_URL is https

    FRONTEND_URL: str = "http://localhost:5173"

    SMTP_HOST: str | None = None
    SMTP_PORT: int = 587
    SMTP_USER: str | None = None
    SMTP_PASSWORD: str | None = None
    SMTP_TLS: bool = True
    SMTP_FROM_EMAIL: str | None = None

    GOOGLE_CLIENT_ID: str | None = None
    GOOGLE_CLIENT_SECRET: str | None = None
    APPLE_CLIENT_ID: str | None = None
    APPLE_CLIENT_SECRET: str | None = None

    MAX_ACTIVE_SESSIONS: int = 5

    MAX_LOGIN_ATTEMPTS: int = 5
    LOGIN_LOCKOUT_MINUTES: int = 15

    OPENAI_API_KEY: str | None = None
    OPENAI_MODEL: str = "gpt-4o-mini"
    # Sends a webcam frame from every student to OpenAI every 20 seconds.
    # Off by default: it needs student (or guardian) consent, and costs money.
    VISION_PROCTORING_ENABLED: bool = False
    # Seconds to wait for any AI provider before giving up.
    AI_TIMEOUT_SECONDS: float = 45.0

    GROQ_API_KEY: str | None = None
    GROQ_MODEL: str = "llama-3.3-70b-versatile"

    RATE_LIMIT_SIGNUP: str = "5/minute"
    RATE_LIMIT_LOGIN: str = "10/minute"
    # Every page load uses one, and a whole class can share one internet address.
    RATE_LIMIT_REFRESH: str = "600/minute"
    RATE_LIMIT_FORGOT_PASSWORD: str = "3/minute"
    RATE_LIMIT_RESET_PASSWORD: str = "5/minute"
    RATE_LIMIT_VERIFY_EMAIL: str = "10/minute"
    RATE_LIMIT_RESEND_VERIFICATION: str = "3/minute"
    RATE_LIMIT_UPDATE_PROFILE: str = "10/minute"
    RATE_LIMIT_TOTP_VERIFY: str = "10/minute"
    RATE_LIMIT_UPLOAD_PHOTO: str = "5/minute"
    RATE_LIMIT_WEBAUTHN: str = "10/minute"

    WEBAUTHN_RP_NAME: str = "Skillo"
    WEBAUTHN_RP_ID: str = ""  # empty: the host name in FRONTEND_URL

    # Live video between networks that block a direct connection (coturn).
    # See coturn/README.md.
    TURN_URLS: list[str] = []
    TURN_SECRET: str = ""

    SENTRY_DSN: str | None = None
    SENTRY_ENVIRONMENT: str = "development"
    ENABLE_METRICS: bool = True
    LOG_LEVEL: str = "INFO"
    LOG_FORMAT: str = "json"  # "json" or "console"

    UPLOAD_DIR: str = "uploads"
    MAX_UPLOAD_SIZE: int = 5 * 1024 * 1024
    ALLOWED_EXTENSIONS: list[str] = ["jpg", "jpeg", "png", "webp"]

    @model_validator(mode="after")
    def validate_secret_key(self):
        insecure = not self.SECRET_KEY or self.SECRET_KEY == "change-me-in-production" or len(self.SECRET_KEY) < 32
        if not insecure:
            return self
        if self.SENTRY_ENVIRONMENT.lower() in ("production", "prod", "staging"):
            raise ValueError(
                "SECRET_KEY must be set to a random value of at least 32 characters "
                "outside development. Generate one with: python -c \"import secrets; print(secrets.token_urlsafe(48))\""
            )
        # Development: never fall back to a shared, publicly known key. A random
        # per-process key only means access tokens are re-issued (via the
        # refresh cookie) after a restart.
        warnings.warn(
            "SECRET_KEY is missing, default or shorter than 32 characters; using a random key for this run. "
            "Set SECRET_KEY in .env.",
            stacklevel=2,
        )
        self.SECRET_KEY = secrets.token_urlsafe(48)
        return self

    @model_validator(mode="after")
    def follow_site_address(self):
        site = urlparse(self.FRONTEND_URL)
        self.COOKIE_SECURE = self.COOKIE_SECURE or site.scheme == "https"
        self.WEBAUTHN_RP_ID = self.WEBAUTHN_RP_ID or site.hostname or "localhost"
        return self

    @model_validator(mode="after")
    def validate_turn(self):
        if self.TURN_URLS and not self.TURN_SECRET:
            raise ValueError("TURN_URLS needs TURN_SECRET: the same value as static-auth-secret in turnserver.conf")
        if self.TURN_SECRET and not self.TURN_URLS:
            # The relay from compose.yaml runs on the same server as the site.
            site = urlparse(self.FRONTEND_URL)
            self.TURN_URLS = [f"turn:{site.hostname}:3478", f"turn:{site.hostname}:3478?transport=tcp"]
            if site.scheme == "https":
                self.TURN_URLS.append(f"turns:{site.hostname}:5349?transport=tcp")
        return self

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"
        case_sensitive = True
        # A line Skillo does not know must not stop it, and an error must not print passwords.
        extra = "ignore"
        hide_input_in_errors = True


settings = Settings()
