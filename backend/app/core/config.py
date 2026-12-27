"""Application settings, loaded from environment variables (never hardcode secrets)."""
from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "development"
    database_url: str
    jwt_secret: str = Field(min_length=32)
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 15
    refresh_token_days: int = 7
    cors_origins: str = "http://localhost:5173"
    cookie_secure: bool = True
    encryption_key: str = Field(min_length=32)  # urlsafe-base64 of 32 random bytes (the KEK)
    encryption_key_id: str = "k1"
    # SSRF guard: when false (production) connections to private/loopback/link-local hosts are refused.
    allow_private_db_hosts: bool = False
    frontend_url: str = "http://localhost:5173"
    connect_timeout_seconds: int = 8
    max_failed_logins: int = 5
    # Per-IP request limits. Only the browser-test server turns this off (many sign-ups from one IP); never in production.
    rate_limit_enabled: bool = True
    # Number of reverse proxies in front of the API that each append to X-Forwarded-For (0 = none: the header is ignored).
    # Too low = every user shares the proxy's IP; too high = callers can forge their IP. Count the hops of YOUR topology.
    # Email. `log` prints messages (one-time tokens included) and is for development only; production must use `smtp`.
    email_backend: Literal["log", "smtp"] = "log"
    email_from: str = "AI SQL Assistant <no-reply@localhost>"
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_user: str | None = None
    smtp_password: str | None = None
    smtp_starttls: bool = True
    smtp_ssl: bool = False  # implicit TLS (usually port 465); overrides starttls
    trusted_proxy_hops: int = Field(default=0, ge=0, le=5)
    # AI assistant. The key comes only from the environment; without it the AI endpoints answer 503.
    anthropic_api_key: str | None = None
    # "anthropic" = API key (pay-per-use, the supported production path). "claude_subscription" = a `claude setup-token`
    # token via the Agent SDK: personal dev/testing only, refused in production.
    llm_provider: Literal["anthropic", "claude_subscription"] = "anthropic"
    claude_code_oauth_token: str | None = None
    ai_model: str = "claude-sonnet-5-5"
    ai_max_output_tokens: int = 2000
    ai_timeout_seconds: int = 60
    # No payment provider exists yet. True lets an org admin switch to a paid plan for free (dev/demo); set False in production.
    billing_allow_unpaid_upgrades: bool = True
    ai_max_context_tables: int = 40  # tables rendered into one prompt; larger schemas are narrowed by relevance
    lockout_minutes: int = 15
    # Sign in with Microsoft. Set all three plus ALLOWED_USERS; PASSWORD_LOGIN=false then makes it the only way in.
    azure_tenant_id: str = ""
    azure_client_id: str = ""
    azure_client_secret: str = ""
    allowed_users: str = ""  # comma-separated work e-mails
    password_login: bool = True
    # The owner's explicit choice to run a subscription token on a deployed, Microsoft-only, allow-listed site.
    allow_subscription_in_production: bool = False
    static_dir: str = ""  # built frontend served by the API (single-service deployment)

    @field_validator("database_url")
    @classmethod
    def _async_driver(cls, v: str) -> str:
        for prefix in ("postgres://", "postgresql://"):  # the form hosting providers hand out
            if v.startswith(prefix):
                return "postgresql+asyncpg://" + v[len(prefix):]
        return v

    @property
    def allowed_user_list(self) -> list[str]:
        return [u.strip().lower() for u in self.allowed_users.split(",") if u.strip()]

    @property
    def microsoft_enabled(self) -> bool:
        return bool(self.azure_tenant_id and self.azure_client_id and self.azure_client_secret and self.allowed_user_list)

    @model_validator(mode="after")
    def _production_guards(self):
        if not self.password_login and not self.microsoft_enabled:
            raise ValueError("PASSWORD_LOGIN=false needs AZURE_TENANT_ID, AZURE_CLIENT_ID, AZURE_CLIENT_SECRET and ALLOWED_USERS")
        if self.app_env == "production":
            if not self.rate_limit_enabled:
                raise ValueError("RATE_LIMIT_ENABLED cannot be false in production")
            if self.password_login and (self.email_backend != "smtp" or not self.smtp_host):
                raise ValueError("EMAIL_BACKEND=smtp and SMTP_HOST are required in production (the log backend prints one-time tokens)")
            if self.billing_allow_unpaid_upgrades:
                raise ValueError("BILLING_ALLOW_UNPAID_UPGRADES must be false in production (no payment provider is integrated)")
            if self.llm_provider != "anthropic" and not (self.allow_subscription_in_production and not self.password_login):
                raise ValueError("LLM_PROVIDER must be 'anthropic' (API key) in production; a subscription token may not serve other users")
        return self

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
