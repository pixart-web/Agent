from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url

from app.core.network import is_private_endpoint


class Settings(BaseSettings):
    app_name: str = "Kiko API"
    app_env: str = "development"
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    web_origins: str = "http://localhost:3000"
    trusted_hosts: str = "localhost,127.0.0.1,testserver,api"
    observability_metrics_enabled: bool = True
    observability_metrics_token: SecretStr | None = None
    database_url: str = "postgresql+psycopg://agent:agent@localhost:5432/agent"
    redis_url: str = "redis://localhost:6379/0"
    service_connect_timeout_seconds: int = 2
    auth_secret_key: str = Field(min_length=32)
    auth_algorithm: Literal["HS256"] = "HS256"
    access_token_expire_minutes: int = Field(default=15, gt=0)
    refresh_token_expire_days: int = Field(default=30, gt=0)
    auth_cookie_secure: bool = False
    auth_cookie_samesite: Literal["lax", "strict", "none"] = "lax"
    auth_cookie_domain: str | None = None
    auth_rate_limit_enabled: bool = True
    auth_rate_limit_requests: int = Field(default=10, gt=0)
    auth_rate_limit_window_seconds: int = Field(default=60, gt=0)
    auth_rate_limit_fail_open: bool = True
    auth_cleanup_retention_days: int = Field(default=7, ge=0)
    auth_require_email_verification: bool = True
    email_verification_expire_minutes: int = Field(default=60, ge=10, le=1440)
    password_reset_expire_minutes: int = Field(default=30, ge=10, le=240)
    account_token_resend_cooldown_seconds: int = Field(default=60, ge=30, le=3600)
    workspace_invitation_expire_hours: int = Field(default=72, ge=1, le=720)
    legal_terms_version: str = Field(default="2026-10-10", min_length=1, max_length=32)
    legal_privacy_version: str = Field(default="2026-10-10", min_length=1, max_length=32)
    public_web_url: str = "http://localhost:3000"
    transactional_email_enabled: bool = False
    transactional_email_from: str | None = None
    smtp_host: str | None = None
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    smtp_starttls: bool = True
    transactional_email_batch_size: int = Field(default=25, ge=1, le=200)
    transactional_email_max_attempts: int = Field(default=5, ge=1, le=20)
    # Local AI only: Kiko never calls an external inference API (OpenAI, Anthropic, Gemini…).
    # "ollama" = models served on loopback or a private network; "fake" = injected in tests.
    ai_provider: Literal["ollama", "fake"] = "ollama"
    ai_local_base_url: str = "http://127.0.0.1:11434"
    ai_local_model: str = Field(default="gemma4:12b-it-qat", min_length=1, max_length=200)
    ai_local_structured_mode: Literal["native_schema", "prompted"] = "native_schema"
    ai_local_think: bool = False
    ai_local_keep_alive: str = Field(default="30m", min_length=1, max_length=16)
    ai_local_num_ctx: int = Field(default=8192, ge=2048, le=131072)
    ai_request_timeout_seconds: float = Field(default=180, gt=0, le=1800)
    # Local image generation (Ollama image models; empty = disabled)
    ai_image_model: str = Field(default="x/flux2-klein", max_length=200)
    # Ollama that serves image models; empty = the text model's AI_LOCAL_BASE_URL. Must be
    # loopback or a private host, like the text runtime.
    ai_image_base_url: str = ""
    ai_image_timeout_seconds: float = Field(default=600, gt=0, le=3600)
    media_storage_dir: str = "/data/media"
    ai_max_retries: int = Field(default=2, ge=0, le=5)
    supervisor_max_tasks: int = Field(default=20, ge=1, le=100)
    supervisor_max_command_chars: int = Field(default=10_000, ge=100, le=100_000)
    supervisor_max_feedback_chars: int = Field(default=5_000, ge=100, le=50_000)
    celery_broker_url: str = "redis://redis:6379/1"
    celery_result_backend: str | None = None
    execution_default_timeout_seconds: int = Field(default=60, gt=0)
    execution_max_retries: int = Field(default=3, ge=0, le=10)
    execution_stale_after_seconds: int = Field(default=900, ge=30)
    outbox_poll_interval_seconds: float = Field(default=2, gt=0)
    outbox_batch_size: int = Field(default=50, ge=1, le=500)
    outbox_max_attempts: int = Field(default=10, ge=1, le=100)

    agent_max_context_chars: int = Field(default=20_000, ge=1_000, le=100_000)
    agent_max_actions_per_task: int = Field(default=10, ge=1, le=50)
    agent_max_feedback_chars: int = Field(default=5_000, ge=100, le=50_000)
    # One read-only lookup round: when a task names no records, the agent may first list or
    # search internal data (CRM, marketing, knowledge) and then act on what it found.
    agent_lookup_round_enabled: bool = True
    # How often the automation scheduler looks for due schedules.
    automation_scheduler_interval_seconds: float = Field(default=30.0, ge=1.0, le=3600.0)
    # Celery queue for model work (plans, agent runs), served by a dedicated low-concurrency
    # worker so AI calls never queue inside the model runtime past their timeout and never
    # hold up approved actions.
    ai_task_queue: str = Field(default="ai", min_length=1, max_length=64)
    approval_expire_hours: int = Field(default=24, ge=1, le=720)
    github_integration_enabled: bool = False
    github_token: SecretStr | None = None
    github_allowed_repositories: str = ""
    github_api_timeout_seconds: float = Field(default=30, gt=0, le=120)
    github_protected_branches: str = "main"
    github_allowed_branch_prefixes: str = "feature/,fix/,chore/,docs/"
    github_max_file_bytes: int = Field(default=500_000, ge=1_000, le=5_000_000)
    github_max_output_chars: int = Field(default=100_000, ge=1_000, le=1_000_000)
    codex_integration_enabled: bool = False
    codex_runner: Literal["cli"] = "cli"
    codex_credential_configured: bool = False
    codex_binary: str = Field(default="codex", min_length=1, max_length=500)
    codex_api_key: SecretStr | None = None
    codex_model: str | None = Field(default=None, max_length=128)
    codex_timeout_seconds: int = Field(default=1800, ge=60, le=7200)
    codex_max_output_chars: int = Field(default=200_000, ge=1_000, le=1_000_000)
    codex_workspace_root: str = Field(default="/tmp/kiko-codex", min_length=1, max_length=1000)
    codex_allowed_repositories: str = ""
    codex_max_changed_files: int = Field(default=100, ge=1, le=1000)
    codex_max_diff_bytes: int = Field(default=2_000_000, ge=10_000, le=20_000_000)
    codex_retain_workspaces: bool = False
    email_integration_enabled: bool = False
    email_provider: Literal["gmail"] = "gmail"
    google_client_id: str | None = None
    google_client_secret: SecretStr | None = None
    google_redirect_uri: str | None = None
    email_allowed_accounts: str = ""
    email_internal_domains: str = ""
    email_max_body_chars: int = Field(default=50_000, ge=1_000, le=1_000_000)
    email_max_attachment_bytes: int = Field(default=10_000_000, ge=0)
    email_send_enabled: bool = False
    email_mark_read_enabled: bool = False
    integration_encryption_key: SecretStr | None = None
    # Pixart ecosystem registry: read-only health checks of registered products (off by
    # default). Loopback/private addresses are refused unless explicitly allowed (local tests).
    pixart_apps_health_checks_enabled: bool = False
    pixart_apps_allow_private_hosts: bool = False
    # Outbound calls from workspace connections to Pixart products (off by default).
    pixart_connectors_enabled: bool = False
    # Marketing Autopilot. Without META_INTEGRATION_ENABLED every social account and ad
    # campaign uses the local simulation provider (nothing leaves the machine).
    meta_integration_enabled: bool = False
    meta_graph_base_url: str = "https://graph.facebook.com"
    meta_graph_version: str = "v23.0"
    meta_ad_account_id: str | None = None
    meta_ads_access_token: SecretStr | None = None
    autopilot_publish_batch_size: int = Field(default=20, ge=1, le=200)
    autopilot_metrics_interval_minutes: int = Field(default=60, ge=5, le=1440)
    # JSON written by backup_database ({completed_at, size, sha256}) and exported on /metrics.
    backup_status_file: str | None = None
    email_max_recipients: int = Field(default=10, ge=1, le=100)
    email_max_search_results: int = Field(default=100, ge=1, le=500)
    email_api_timeout_seconds: float = Field(default=30, gt=0, le=120)
    email_oauth_state_expire_minutes: int = Field(default=10, ge=1, le=60)
    calendar_integration_enabled: bool = False
    calendar_provider: Literal["google_calendar"] = "google_calendar"
    google_calendar_redirect_uri: str | None = None
    calendar_allowed_accounts: str = ""
    calendar_internal_domains: str = ""
    calendar_write_enabled: bool = False
    calendar_max_attendees: int = Field(default=50, ge=1, le=500)
    calendar_max_results: int = Field(default=100, ge=1, le=500)
    calendar_api_timeout_seconds: float = Field(default=30, gt=0, le=120)
    calendar_oauth_state_expire_minutes: int = Field(default=10, ge=1, le=60)
    # --- Kiko 0.7: autonomy, business agents, connectors and ecosystem --------------------
    # Commands that Kiko creates on its own (goal steps, accepted suggestions, WhatsApp orders)
    # are planned at once by the supervisor; every action still goes through approvals.
    autonomy_auto_plan: bool = False
    autonomy_scan_interval_minutes: int = Field(default=15, ge=1, le=1440)
    linkedin_integration_enabled: bool = False
    linkedin_api_base_url: str = "https://api.linkedin.com"
    linkedin_api_version: str = "202511"
    tiktok_integration_enabled: bool = False
    tiktok_api_base_url: str = "https://open.tiktokapis.com"
    google_ads_integration_enabled: bool = False
    google_ads_api_base_url: str = "https://googleads.googleapis.com"
    google_ads_api_version: str = "v21"
    google_ads_customer_id: str | None = None
    google_ads_login_customer_id: str | None = None
    google_ads_developer_token: SecretStr | None = None
    google_ads_access_token: SecretStr | None = None
    microsoft_integration_enabled: bool = False
    microsoft_client_id: str | None = None
    microsoft_client_secret: SecretStr | None = None
    microsoft_tenant: str = "common"
    microsoft_redirect_uri: str | None = None
    whatsapp_graph_base_url: str = "https://graph.facebook.com"
    # Vision model for local OCR; empty = AI_LOCAL_MODEL (Gemma 4 reads images).
    ai_local_vision_model: str = Field(default="", max_length=200)
    speech_enabled: bool = True
    speech_model: str = Field(default="small", min_length=1, max_length=64)
    speech_model_dir: str = "~/.kiko-local/models/whisper"
    speech_delete_audio: bool = True
    # Kiko as the identity provider (OIDC) for Pixart apps. Empty issuer = public API URL.
    sso_issuer: str = ""
    sso_signing_key_file: str = "~/.kiko-local/sso-signing-key.pem"
    sso_code_expire_seconds: int = Field(default=120, ge=30, le=600)
    sso_token_expire_minutes: int = Field(default=60, ge=5, le=1440)
    public_api_url: str = "http://localhost:8000"
    # Public https address that Meta and other services use to reach Kiko's webhooks. On this
    # Mac a temporary Cloudflare tunnel writes its address to this file; empty = public_api_url.
    webhook_public_url: str = ""
    webhook_public_url_file: str = ""
    webhook_max_attempts: int = Field(default=8, ge=1, le=50)
    webhook_allow_private_hosts: bool = False
    # Desktop update channel: a JSON manifest {"version", "notes", "url"} as a local file path
    # or an https URL. Empty = no channel ("Procurar atualizações" says so).
    desktop_update_manifest: str = ""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @field_validator(
        "auth_cookie_domain",
        "github_token",
        "codex_api_key",
        "codex_model",
        "google_client_id",
        "google_client_secret",
        "google_redirect_uri",
        "google_calendar_redirect_uri",
        "integration_encryption_key",
        "observability_metrics_token",
        "transactional_email_from",
        "smtp_host",
        "smtp_username",
        "smtp_password",
        "google_ads_customer_id",
        "google_ads_login_customer_id",
        "google_ads_developer_token",
        "google_ads_access_token",
        "microsoft_client_id",
        "microsoft_client_secret",
        "microsoft_redirect_uri",
        mode="before",
    )
    @classmethod
    def empty_optional_string_is_none(cls, value: object) -> object:
        return None if value == "" else value

    @field_validator("ai_provider", mode="before")
    @classmethod
    def reject_external_ai(cls, value: object) -> object:
        if isinstance(value, str) and value.strip().lower() not in {"ollama", "fake"}:
            raise ValueError(
                "Kiko uses local AI only: set AI_PROVIDER=ollama (external inference APIs "
                "such as OpenAI are not supported)"
            )
        return value

    @field_validator("ai_local_model")
    @classmethod
    def require_non_empty_model(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("AI_LOCAL_MODEL must not be empty")
        return normalized

    @field_validator("ai_local_base_url")
    @classmethod
    def require_private_ai_endpoint(cls, value: str) -> str:
        if not is_private_endpoint(value):
            raise ValueError(
                "AI_LOCAL_BASE_URL must point to loopback or a private network host "
                "(local AI runtime only)"
            )
        return value.rstrip("/")

    @property
    def web_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.web_origins.split(",") if origin.strip()]

    @property
    def trusted_host_list(self) -> list[str]:
        return [host.strip() for host in self.trusted_hosts.split(",") if host.strip()]

    @property
    def github_allowed_repository_list(self) -> list[str]:
        return [
            item.strip() for item in self.github_allowed_repositories.split(",") if item.strip()
        ]

    @property
    def github_protected_branch_list(self) -> list[str]:
        return [item.strip() for item in self.github_protected_branches.split(",") if item.strip()]

    @property
    def github_allowed_branch_prefix_list(self) -> list[str]:
        return [
            item.strip() for item in self.github_allowed_branch_prefixes.split(",") if item.strip()
        ]

    @property
    def codex_allowed_repository_list(self) -> list[str]:
        return [item.strip() for item in self.codex_allowed_repositories.split(",") if item.strip()]

    @property
    def email_allowed_account_list(self) -> list[str]:
        return [
            item.strip().lower() for item in self.email_allowed_accounts.split(",") if item.strip()
        ]

    @property
    def email_internal_domain_list(self) -> list[str]:
        return [
            item.strip().lower() for item in self.email_internal_domains.split(",") if item.strip()
        ]

    @property
    def calendar_allowed_account_list(self) -> list[str]:
        return [
            item.strip().lower()
            for item in self.calendar_allowed_accounts.split(",")
            if item.strip()
        ]

    @property
    def calendar_internal_domain_list(self) -> list[str]:
        return [
            item.strip().lower()
            for item in self.calendar_internal_domains.split(",")
            if item.strip()
        ]

    @model_validator(mode="after")
    def validate_production_security(self) -> "Settings":
        if not self.web_origin_list:
            raise ValueError("WEB_ORIGINS must contain at least one origin")
        if "*" in self.web_origin_list:
            raise ValueError("WEB_ORIGINS cannot contain a wildcard with credentials")
        if self.auth_cookie_samesite == "none" and not self.auth_cookie_secure:
            raise ValueError("SameSite=None requires AUTH_COOKIE_SECURE=true")
        if self.github_integration_enabled and not self.github_allowed_repository_list:
            raise ValueError("GitHub integration requires at least one allowed repository")
        if self.codex_integration_enabled and not self.codex_allowed_repository_list:
            raise ValueError("Codex integration requires at least one allowed repository")
        if self.email_integration_enabled:
            required = (
                self.google_client_id,
                self.google_client_secret,
                self.google_redirect_uri,
                self.integration_encryption_key,
            )
            if not all(required):
                raise ValueError("Email integration requires Google OAuth and encryption settings")
            if not self.email_allowed_account_list:
                raise ValueError("Email integration requires at least one allowed account")
        if self.calendar_integration_enabled:
            required = (
                self.google_client_id,
                self.google_client_secret,
                self.google_calendar_redirect_uri,
                self.integration_encryption_key,
            )
            if not all(required):
                raise ValueError(
                    "Calendar integration requires Google OAuth and encryption settings"
                )
            if not self.calendar_allowed_account_list:
                raise ValueError("Calendar integration requires at least one allowed account")
        if self.app_env.lower() == "production":
            insecure_markers = ("development", "example", "change-me", "replace")
            if any(marker in self.auth_secret_key.lower() for marker in insecure_markers):
                raise ValueError("Production requires a non-example authentication secret")
            if not self.auth_cookie_secure:
                raise ValueError("Production requires AUTH_COOKIE_SECURE=true")
            if self.auth_rate_limit_fail_open:
                raise ValueError("Production requires AUTH_RATE_LIMIT_FAIL_OPEN=false")
            default_hosts = {"localhost", "127.0.0.1", "testserver", "api"}
            if (
                not self.trusted_host_list
                or "*" in self.trusted_host_list
                or set(self.trusted_host_list) == default_hosts
            ):
                raise ValueError("Production requires an explicit TRUSTED_HOSTS allowlist")
            if any(not origin.startswith("https://") for origin in self.web_origin_list):
                raise ValueError("Production WEB_ORIGINS must use HTTPS")
            database = make_url(self.database_url)
            if database.username == "agent" and database.password == "agent":
                raise ValueError("Production cannot use the default database credentials")
            if not self.observability_metrics_enabled:
                raise ValueError("Production requires observability metrics")
            if self.observability_metrics_token is None:
                raise ValueError("Production metrics require OBSERVABILITY_METRICS_TOKEN")
            if self.ai_provider == "fake":
                raise ValueError("Production cannot use the fake AI provider")
            if self.codex_integration_enabled:
                raise ValueError(
                    "Codex integration uses an external AI service and is excluded by the "
                    "local-AI policy"
                )
            if self.auth_require_email_verification and not self.transactional_email_enabled:
                raise ValueError(
                    "Production email verification requires TRANSACTIONAL_EMAIL_ENABLED=true"
                )
            if self.transactional_email_enabled and not all(
                (self.transactional_email_from, self.smtp_host)
            ):
                raise ValueError("Transactional email requires sender and SMTP host")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
