import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    environment: str
    ai_provider: str
    anthropic_api_key: str | None
    anthropic_model: str
    ai_max_tokens: int
    ai_timeout_seconds: float
    ai_max_retries: int
    nebius_api_key: str | None
    nebius_base_url: str | None
    cors_origins: tuple[str, ...]

    @classmethod
    def from_environment(cls) -> "Settings":
        return cls(
            environment=os.getenv("ENVIRONMENT", "development"),
            ai_provider=os.getenv("AI_PROVIDER", "anthropic").strip().lower(),
            anthropic_api_key=os.getenv("ANTHROPIC_API_KEY") or None,
            anthropic_model=os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5-5"),
            ai_max_tokens=int(os.getenv("AI_MAX_TOKENS", "2048")),
            ai_timeout_seconds=float(os.getenv("AI_TIMEOUT_SECONDS", "30")),
            ai_max_retries=int(os.getenv("AI_MAX_RETRIES", "2")),
            nebius_api_key=os.getenv("NEBIUS_API_KEY") or None,
            nebius_base_url=os.getenv("NEBIUS_BASE_URL") or None,
            cors_origins=tuple(
                origin.strip()
                for origin in os.getenv(
                    "FRONTEND_ORIGIN", "http://localhost:5173"
                ).split(",")
                if origin.strip()
            ),
        )


settings = Settings.from_environment()
