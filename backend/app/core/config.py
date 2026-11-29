from pydantic_settings import BaseSettings
from typing import Optional

DEV_SECRET_KEY = "novascan_secret_jwt_key_2026"
DEV_ENCRYPTION_KEY = "novascan_master_aes256_key"


class Settings(BaseSettings):
    PROJECT_NAME: str = "NovaScan AI"
    API_V1_STR: str = "/api/v1"
    
    # Environment Base URLs
    FRONTEND_URL: str = "http://localhost:3000"
    BASE_URL: str = "http://localhost:8000"
    
    # Runtime environment: development | staging | production. Production
    # refuses to start with the built-in development secrets.
    ENVIRONMENT: str = "development"
    APP_VERSION: str = "1.0.0"

    # Security
    SECRET_KEY: str = DEV_SECRET_KEY
    ENCRYPTION_SECRET_KEY: Optional[str] = DEV_ENCRYPTION_KEY
    # Comma-separated keys that older data may still be encrypted with. Used
    # only for decryption; run scripts/rotate_encryption_key.py to re-encrypt.
    ENCRYPTION_PREVIOUS_KEYS: Optional[str] = None
    # Short-lived access tokens; sessions are extended with a rotating refresh
    # token kept in an httpOnly cookie.
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    REFRESH_TOKEN_EXPIRE_DAYS: int = 30
    SESSION_IDLE_TIMEOUT_DAYS: int = 14
    REFRESH_COOKIE_NAME: str = "ns_refresh"
    # "lax" when the frontend proxies /api/v1 (same site, recommended);
    # "none" when the browser calls the backend on another domain.
    COOKIE_SAMESITE: str = "lax"
    COOKIE_SECURE: Optional[bool] = None  # defaults to True outside development
    COOKIE_DOMAIN: Optional[str] = None
    ENABLE_DEV_LOGIN: bool = False
    # Additional browser origins allowed by CORS (comma-separated).
    CORS_ORIGINS: Optional[str] = None
    # Number of reverse proxies in front of the API (Render = 1, Vercel
    # rewrite + Render = 2). Used to read the client IP from X-Forwarded-For.
    TRUSTED_PROXY_HOPS: int = 1

    # Rate limiting (Redis when available, in-process otherwise)
    RATE_LIMIT_ENABLED: bool = True
    RATE_LIMIT_PER_IP_PER_MINUTE: int = 600
    LOGIN_MAX_FAILURES: int = 10
    LOGIN_LOCKOUT_MINUTES: int = 15

    # Multi-factor authentication (TOTP)
    MFA_ISSUER: str = "NovaScan"

    # Observability
    LOG_LEVEL: str = "INFO"
    LOG_JSON: Optional[bool] = None  # defaults to True outside development
    SENTRY_DSN: Optional[str] = None
    SENTRY_TRACES_SAMPLE_RATE: float = 0.05
    METRICS_ENABLED: bool = True
    METRICS_TOKEN: Optional[str] = None  # require "Bearer <token>" on /metrics

    RUN_MIGRATIONS_ON_STARTUP: bool = True

    # Background jobs (MongoDB-backed queue with retries)
    JOBS_WORKER_IN_API: bool = True
    JOBS_CONCURRENCY: int = 4
    JOBS_MAX_ATTEMPTS: int = 5
    JOBS_LEASE_SECONDS: int = 600
    JOBS_POLL_SECONDS: float = 1.0
    JOBS_EAGER: bool = False  # run jobs inline at enqueue time (tests, debugging)

    # Data retention: scans and events older than this are deleted unless an
    # organization sets its own value (0 = keep forever).
    DEFAULT_RETENTION_DAYS: int = 365
    AUDIT_RETENTION_DAYS: int = 730

    # Notifications
    WEEKLY_DIGEST_ENABLED: bool = True
    WEEKLY_DIGEST_WEEKDAY: int = 0  # Monday (UTC)
    WEEKLY_DIGEST_HOUR: int = 9
    
    # Database
    MONGODB_URL: str = "mongodb://localhost:27017"
    DB_NAME: str = "novascan"
    REDIS_URL: str = "redis://localhost:6379"
    
    # AI Fallback Key
    GEMINI_API_KEY: Optional[str] = None
    # Self-hosted LLM (used when an org selects the "ollama" provider)
    OLLAMA_BASE_URL: Optional[str] = "http://localhost:11434"
    OLLAMA_MODEL: Optional[str] = "llama3"

    # PR merge gating (GitHub Checks). Score at or above this fails the check.
    DEFAULT_MERGE_BLOCK_THRESHOLD: int = 7
    # Deterministic scanners; disable OSV lookups for fully air-gapped installs.
    SCANNERS_ENABLED: bool = True
    OSV_ENABLED: bool = True
    # Minimum score for PRs touching DB schema, auth or payment code. Kept
    # below the default merge threshold so path matches alone never block.
    SENSITIVE_AREA_SCORE_FLOOR: int = 6

    # Large diffs are reviewed one group of files at a time, then combined.
    LLM_MAX_DIFF_CHARS_PER_CALL: int = 14000
    LLM_MAX_CHUNKS: int = 6

    # Team context (RAG): Slack, Jira and meeting notes fetched at PR time,
    # ranked in memory and discarded. Only cited excerpts are kept on the scan.
    TEAM_CONTEXT_ENABLED: bool = True
    TEAM_CONTEXT_LOOKBACK_DAYS: int = 14
    TEAM_CONTEXT_MAX_ITEMS: int = 8
    TEAM_CONTEXT_STORE_EXCERPTS: bool = True
    EMBEDDINGS_ENABLED: bool = True

    # Git history risk signals (churn, past fixes, ownership).
    HISTORY_SIGNALS_ENABLED: bool = True
    HISTORY_LOOKBACK_DAYS: int = 180
    HISTORY_MAX_FILES: int = 15

    # Learning from developer feedback.
    FEEDBACK_EXAMPLES_ENABLED: bool = True
    RULE_SUPPRESSION_MIN_LABELS: int = 5
    RULE_SUPPRESSION_MAX_PRECISION: float = 0.2
    CALIBRATION_MIN_LABELS: int = 150

    # Slack request signing (verifies interactive button callbacks)
    SLACK_SIGNING_SECRET: Optional[str] = None

    # --- Enterprise OAuth 2.0 Connectors Settings ---
    # Repository-scoped GitHub App OAuth. Legacy OAuth App credentials remain
    # available as a fallback for older installations.
    GITHUB_APP_ID: Optional[str] = None
    GITHUB_APP_SLUG: Optional[str] = None
    GITHUB_APP_PRIVATE_KEY: Optional[str] = None
    # Optional single-line alternative for hosts that mangle multiline PEM env vars.
    GITHUB_APP_PRIVATE_KEY_BASE64: Optional[str] = None
    GITHUB_APP_CLIENT_ID: Optional[str] = None
    GITHUB_APP_CLIENT_SECRET: Optional[str] = None
    GITHUB_WEBHOOK_SECRET: Optional[str] = None
    GITHUB_CLIENT_ID: Optional[str] = None
    GITHUB_CLIENT_SECRET: Optional[str] = None
    GITHUB_APP_NAME: Optional[str] = "novascan-ai-app"
    GITHUB_REDIRECT_URI: Optional[str] = None

    SLACK_CLIENT_ID: Optional[str] = None
    SLACK_CLIENT_SECRET: Optional[str] = None
    SLACK_REDIRECT_URI: Optional[str] = None

    JIRA_CLIENT_ID: Optional[str] = None
    JIRA_CLIENT_SECRET: Optional[str] = None
    JIRA_REDIRECT_URI: Optional[str] = None

    NOTION_CLIENT_ID: Optional[str] = None
    NOTION_CLIENT_SECRET: Optional[str] = None
    NOTION_REDIRECT_URI: Optional[str] = None

    GOOGLE_CLIENT_ID: Optional[str] = None
    GOOGLE_CLIENT_SECRET: Optional[str] = None
    GOOGLE_DRIVE_API_KEY: Optional[str] = None
    GOOGLE_CLOUD_PROJECT_NUMBER: Optional[str] = None

    @property
    def is_production(self) -> bool:
        env = (self.ENVIRONMENT or "").strip().lower()
        if env in ("production", "prod"):
            return True
        if env in ("staging", "test", "testing"):
            return False
        # Unset or "development" while serving a public HTTPS URL: treat as
        # production so a forgotten ENVIRONMENT never ships dev secrets.
        base = (self.BASE_URL or "").lower()
        return base.startswith("https://") and "localhost" not in base and "127.0.0.1" not in base

    @property
    def is_development(self) -> bool:
        return not self.is_production and (self.ENVIRONMENT or "").strip().lower() in ("development", "dev", "local", "")

    @property
    def cookie_secure(self) -> bool:
        if self.COOKIE_SECURE is not None:
            return self.COOKIE_SECURE
        return not self.is_development

    @property
    def log_json(self) -> bool:
        if self.LOG_JSON is not None:
            return self.LOG_JSON
        return not self.is_development

    def security_problems(self) -> list:
        """Configuration that must be fixed before running in production."""
        problems = []
        if self.SECRET_KEY == DEV_SECRET_KEY or len(self.SECRET_KEY or "") < 32:
            problems.append("SECRET_KEY must be set to a random value of at least 32 characters")
        enc = self.ENCRYPTION_SECRET_KEY or ""
        if enc == DEV_ENCRYPTION_KEY or len(enc) < 32:
            problems.append("ENCRYPTION_SECRET_KEY must be set to a random value of at least 32 characters "
                            "(put the old value in ENCRYPTION_PREVIOUS_KEYS, then run scripts/rotate_encryption_key.py)")
        if enc and enc == self.SECRET_KEY:
            problems.append("ENCRYPTION_SECRET_KEY must differ from SECRET_KEY")
        if self.ENABLE_DEV_LOGIN:
            problems.append("ENABLE_DEV_LOGIN must be false in production")
        return problems

    @property
    def google_calendar_redirect(self) -> str:
        # Google returns users to the frontend domain. A Next.js route relays
        # the authorization response to this backend for secure code exchange.
        return "https://nova-scan.vercel.app/api/oauth/google/calendar/callback"

    @property
    def github_redirect(self) -> str:
        return self.GITHUB_REDIRECT_URI or f"{self.BASE_URL.rstrip('/')}/api/v1/oauth/github/callback"

    @property
    def slack_redirect(self) -> str:
        return self.SLACK_REDIRECT_URI or f"{self.BASE_URL.rstrip('/')}/api/v1/oauth/slack/callback"

    @property
    def jira_redirect(self) -> str:
        return self.JIRA_REDIRECT_URI or f"{self.BASE_URL.rstrip('/')}/api/v1/oauth/jira/callback"

    @property
    def notion_redirect(self) -> str:
        return self.NOTION_REDIRECT_URI or f"{self.BASE_URL.rstrip('/')}/api/v1/oauth/notion/callback"

    # Legacy & Token Integrations
    TEST_GITHUB_TOKEN: Optional[str] = None
    TEST_JIRA_URL: Optional[str] = None
    TEST_SLACK_TOKEN: Optional[str] = None
    NOTION_TOKEN: Optional[str] = None
    NOTION_DATABASE_ID: Optional[str] = None

    # Email: the first configured provider wins. Resend (API), Brevo (API,
    # free 300/day) or any SMTP server, e.g. Gmail with an app password
    # (free, ~500/day). Some hosts block outbound SMTP ports on free plans;
    # the two API providers use HTTPS and always work.
    RESEND_API_KEY: Optional[str] = None
    BREVO_API_KEY: Optional[str] = None
    SMTP_HOST: Optional[str] = None
    SMTP_PORT: int = 465
    SMTP_USER: str = "onboarding@resend.dev"
    SMTP_PASSWORD: Optional[str] = None
    EMAIL_FROM: Optional[str] = None       # defaults to SMTP_USER
    EMAIL_FROM_NAME: str = "NovaScan"

    @property
    def email_provider(self) -> Optional[str]:
        if self.RESEND_API_KEY:
            return "resend"
        if self.BREVO_API_KEY:
            return "brevo"
        if self.SMTP_HOST and self.SMTP_PASSWORD:
            return "smtp"
        return None

    class Config:
        env_file = ".env"
        case_sensitive = True
        extra = "ignore"

settings = Settings()
