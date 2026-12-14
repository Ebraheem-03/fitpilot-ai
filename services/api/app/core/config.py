from functools import lru_cache
from typing import Self

from pydantic import AliasChoices, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Environments where the fake LLM provider is allowed (local dev, web e2e, tests, CI).
FAKE_PROVIDER_ENVS = frozenset({"local", "test", "ci"})


class Settings(BaseSettings):
    """All config comes from env (12-factor). Secrets never have real defaults."""

    model_config = SettingsConfigDict(env_file=(".env", "../../.env"), extra="ignore")

    # Fails closed: dev (.env.example), tests (conftest) and e2e (scripts/e2e.sh) set it explicitly.
    fitpilot_env: str = "production"
    database_url: str = "postgresql+psycopg://fitpilot:fitpilot@localhost:5432/fitpilot"
    cors_origins: str = "http://localhost:3000"
    # Tokens are verified against this project's JWKS (ADR-0003); no shared JWT secret.
    # Falls back to the web's public URL so one root .env serves both apps.
    supabase_url: str | None = Field(
        default=None, validation_alias=AliasChoices("SUPABASE_URL", "NEXT_PUBLIC_SUPABASE_URL")
    )

    # The deployed commit, reported by `/health` so the deploy workflow can wait for the new release
    # (M5 S8). Render sets RENDER_GIT_COMMIT itself; unset locally.
    release: str | None = Field(
        default=None, validation_alias=AliasChoices("FITPILOT_RELEASE", "RENDER_GIT_COMMIT")
    )

    # ADR-0006: zero-cost default. Tests/CI use the "fake" provider; budget 0 blocks paid calls.
    llm_provider: str = "groq"  # groq | fake | ollama (app/services/llm/factory.py)
    llm_model: str = "openai/gpt-oss-120b"
    llm_monthly_budget_usd: float = 0.0
    # SecretStr: repr/model_dump/tracebacks show asterisks; unwrap only at the Authorization header
    groq_api_key: SecretStr | None = None
    groq_base_url: str = "https://api.groq.com/openai/v1"
    ollama_base_url: str = "http://localhost:11434/v1"
    # ADR-0006 §3 call settings for structured generation.
    llm_reasoning_effort: str = "low"
    llm_max_completion_tokens: int = 6000
    llm_timeout_s: float = 60.0
    # A 429 whose retry-after is at most this is retried once in-request; longer (the daily cap)
    # fails fast as "coach is busy".
    llm_max_retry_wait_s: float = 10.0
    # Tokens per UTC day this process may spend (Groq free tier: 200K TPD per model). 0 = no cap.
    llm_daily_token_budget: int = 180_000
    # Security audit M4: tokens per UTC day ONE member may use, across plans, nutrition and the
    # coach, so a single member can't use up the shared budget above (a quarter of it). Counted
    # per process, like the budget. 0 = no per-member cap.
    llm_member_daily_token_share: int = Field(default=45_000, ge=0)

    # Security M2: plan generations a member may start per rolling 24 h (replays don't count).
    plan_generations_per_day: int = Field(default=5, ge=1)
    # M4 S5: changes to a plan (member edits, proposals from rules or the assistant) per rolling
    # 24 h. They cost no LLM call; this keeps the version history from being flooded.
    plan_modifications_per_day: int = Field(default=30, ge=1)
    # FR-08: meal plans a member may generate per rolling 24 h (replays and referrals don't count).
    nutrition_plans_per_day: int = Field(default=5, ge=1)
    # FR-09 (ADR-0014 §12): coaching-assistant messages a member may send per rolling 24 h. Counted
    # in this process (like the token ledger). Each is at most two model calls.
    coach_messages_per_day: int = Field(default=40, ge=1)

    # FR-09 (ADR-0014 §6): the API purges chats past 90 days at start and then every interval
    # (app/jobs/purge_chats.py). Off for tests, or when a host cron runs the CLI instead.
    chat_purge_enabled: bool = True
    chat_purge_interval_s: int = Field(default=24 * 3600, ge=60)

    @model_validator(mode="after")
    def _fake_provider_only_in_dev(self) -> Self:
        # The rule-based fake planner answers any request: it must never serve real members.
        if self.llm_provider == "fake" and self.fitpilot_env not in FAKE_PROVIDER_ENVS:
            raise ValueError(
                "LLM_PROVIDER=fake is only allowed when FITPILOT_ENV is one of "
                f"{', '.join(sorted(FAKE_PROVIDER_ENVS))} (got {self.fitpilot_env!r})"
            )
        return self

    @property
    def cors_origin_list(self) -> list[str]:
        origins = [o.strip() for o in self.cors_origins.split(",") if o.strip()]
        if "*" in origins:
            raise ValueError("CORS_ORIGINS must list explicit origins, not '*'")
        return origins


@lru_cache
def get_settings() -> Settings:
    return Settings()
