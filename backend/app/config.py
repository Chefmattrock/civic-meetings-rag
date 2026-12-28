from functools import lru_cache

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Shortest ADMIN_API_TOKEN accepted. `openssl rand -hex 32` gives 64 characters.
ADMIN_API_TOKEN_MIN_LENGTH = 32


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=("../.env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        # A rejected value is usually a secret (a key, a token). Keep it out of the
        # validation error, which ends up in startup logs.
        hide_input_in_errors=True,
    )

    agent_ai_api_key: str = ""
    database_url: str = "postgresql+asyncpg://civic:civic@localhost:5432/civic_meetings"
    openai_api_key: str = ""
    app_base_url: str = "http://localhost:3001"
    agent_ai_rate_limit_per_sec: float = 0.5
    agent_ai_max_retries: int = 3
    agent_ai_429_max_retries: int = 8
    use_agent_ai_for_videos: bool = False
    use_agent_ai_for_transcripts: bool = False
    use_openai_embeddings: bool = False
    use_openai_chat: bool = False
    embedding_model: str = "text-embedding-3-small"
    chat_model: str = "gpt-4o-mini"
    agent_ai_base_url: str = "https://api-lr.agent.ai/v1"
    # Scope discovery/ingestion to one state during pilot (e.g. MA). Empty = all states.
    target_state: str = "MA"

    # whisper.cpp fallback for videos with no captions (workers.transcribe_whisper_cpp).
    # Empty WHISPER_CLI_PATH means "find whisper-cli on PATH". Empty WHISPER_MODEL_PATH means
    # data/models/ggml-base.en.bin under the repo root (docs/configuration.md says where to
    # download it). A relative path is resolved against the directory you run from.
    whisper_cli_path: str = ""
    whisper_model_path: str = ""

    # "Request access" notification email. Off unless BOTH the Resend key and the
    # destination address are set; with either empty the route claims and sends nothing.
    resend_api_key: str = ""
    resend_from_email: str = "onboarding@resend.dev"
    owner_notification_email: str = ""
    # At most this many request-access emails per UTC day across all identities
    # (each identity is also limited to one per UTC day). 0 turns the emails off.
    request_access_daily_cap: int = 20
    query_limit: int = 10
    # Comma-separated emails that bypass query_limit entirely. The bypass only applies
    # to an email proven by a verified Cloudflare Access JWT, never to a header value.
    query_limit_bypass_emails: str = ""
    # Empty in local dev, which keeps the anonymous X-Anonymous-User-Id (a UUID) identity
    # in get_current_identity. Setting either one switches to Access mode, which requires
    # a verified Cloudflare Access JWT on every request; set both for it to work.
    cf_access_team_domain: str = ""
    cf_access_aud: str = ""
    # Shared secret for the admin API (X-Admin-Token header). Empty means the admin
    # router is not mounted at all and its routes return 404. A value shorter than
    # ADMIN_API_TOKEN_MIN_LENGTH is refused when the settings load, so the API (and
    # every worker) fails to start rather than run with a guessable secret.
    admin_api_token: str = ""
    # Interactive docs (/docs, /redoc) and the OpenAPI schema (/openapi.json).
    enable_api_docs: bool = False

    @field_validator("admin_api_token")
    @classmethod
    def _admin_token_is_empty_or_long(cls, value: str) -> str:
        # HTTP strips whitespace around a header value, so surrounding whitespace could
        # never match; drop it here and treat a blank value as "not set".
        value = value.strip()
        if value and len(value) < ADMIN_API_TOKEN_MIN_LENGTH:
            raise ValueError(
                f"ADMIN_API_TOKEN must be at least {ADMIN_API_TOKEN_MIN_LENGTH} characters "
                "(generate one with `openssl rand -hex 32`), or empty to leave the admin "
                "API off"
            )
        return value

    @property
    def embeddings_enabled(self) -> bool:
        """Vector search and vector indexing run only when the flag is on AND there is a key.

        A flag with no key behaves like the flag off, so a half-finished setup degrades to
        keyword search instead of failing on every request.
        """
        return self.use_openai_embeddings and bool(self.openai_api_key.strip())

    @property
    def cf_access_enabled(self) -> bool:
        return bool(self.cf_access_aud or self.cf_access_team_domain)

    def bypass_emails(self) -> set[str]:
        return {e.strip().lower() for e in self.query_limit_bypass_emails.split(",") if e.strip()}


@lru_cache
def get_settings() -> Settings:
    return Settings()
