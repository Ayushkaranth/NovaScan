from pydantic_settings import BaseSettings
from typing import Optional

class Settings(BaseSettings):
    PROJECT_NAME: str = "NovaScan AI"
    API_V1_STR: str = "/api/v1"
    
    # Environment Base URLs
    FRONTEND_URL: str = "http://localhost:3000"
    BASE_URL: str = "http://localhost:8000"
    
    # Security
    SECRET_KEY: str = "novascan_secret_jwt_key_2026"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24 * 7  # 7 days
    ENCRYPTION_SECRET_KEY: Optional[str] = "novascan_master_aes256_key"
    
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

    RESEND_API_KEY: Optional[str] = None
    SMTP_USER: str = "onboarding@resend.dev"

    class Config:
        env_file = ".env"
        case_sensitive = True
        extra = "ignore"

settings = Settings()
