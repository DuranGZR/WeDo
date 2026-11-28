from functools import lru_cache

from pydantic import (
    AnyHttpUrl,
    EmailStr,
    Field,
    PostgresDsn,
    SecretStr,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env",),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = "WeDo API"
    app_version: str = "0.1.0"
    environment: str = "development"
    debug: bool = False
    docs_enabled: bool = True
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    database_url: PostgresDsn = Field(
        default="postgresql+psycopg://wedo:wedo@localhost:5432/wedo"
    )
    jwt_secret_key: str = "development-only-change-me-32chars!"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 30
    frontend_url: str = "http://localhost:3000"
    mobile_scheme: str = "wedo"
    apple_bundle_id: str = "com.durangezer.wedo"
    apple_team_id: str = ""
    apple_key_id: str = ""
    apple_private_key: SecretStr = SecretStr("")
    apple_token_encryption_key: SecretStr = SecretStr("")
    google_web_client_id: str = ""
    resend_api_key: SecretStr = SecretStr("")
    support_sender_email: EmailStr = "contact@durangezer.com"
    moderation_email: EmailStr = "contact@durangezer.com"
    content_blocked_terms: list[str] = [
        "kill yourself",
        "i will kill you",
        "kendini öldür",
        "seni öldüreceğim",
    ]
    content_blocked_domains: list[str] = ["pornhub.com", "xvideos.com", "xnxx.com"]
    public_invite_base_url: str | None = None
    app_store_url: AnyHttpUrl | None = None
    cors_origins: list[str] = []
    rate_limit_per_minute: int = Field(default=120, ge=1, le=10_000)
    auth_rate_limit_per_minute: int = Field(default=10, ge=1, le=100)
    metadata_enabled: bool = True
    expo_push_url: str = "https://exp.host/--/api/v2/push/send"
    trusted_proxies: list[str] = ["127.0.0.1", "::1"]
    trust_proxy_headers: bool = False
    trust_cloudflare_headers: bool = False

    @model_validator(mode="after")
    def validate_production_secrets(self) -> "Settings":
        if self.environment == "production":
            if self.jwt_secret_key.startswith("development-only"):
                raise ValueError(
                    "Production ortamında JWT_SECRET_KEY değiştirilmelidir."
                )
            if len(self.jwt_secret_key) < 32:
                raise ValueError(
                    "Production ortamında JWT_SECRET_KEY en az 32 karakter olmalıdır."
                )
            if self.debug:
                raise ValueError("Production ortamında DEBUG=false olmalıdır.")
            db_url = str(self.database_url).lower()
            is_internal_host = any(
                h in db_url
                for h in (
                    ".internal",
                    "localhost",
                    "127.0.0.1",
                    "@postgres:",
                    "@postgres/",
                    "@db:",
                    "@db/",
                    "::1",
                )
            )
            if not is_internal_host:
                valid_ssl = any(
                    mode in db_url
                    for mode in (
                        "sslmode=require",
                        "sslmode=verify-ca",
                        "sslmode=verify-full",
                    )
                )
                if not valid_ssl:
                    raise ValueError(
                        "Production ortamında DATABASE_URL 'sslmode=require' "
                        "(veya verify-full) içermelidir."
                    )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
