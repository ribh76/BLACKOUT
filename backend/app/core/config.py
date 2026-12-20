import os
from dataclasses import dataclass


def _environment_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"{name} must be a boolean value")


@dataclass(frozen=True)
class Settings:
    environment: str
    ai_provider: str
    anthropic_api_key: str | None
    anthropic_model: str
    ai_max_tokens: int
    ai_timeout_seconds: float
    ai_max_retries: int
    ai_fallback_enabled: bool
    nebius_api_key: str | None
    nebius_model: str
    nebius_base_url: str
    nebius_context_window_tokens: int
    nebius_max_input_tokens: int
    nebius_max_output_tokens: int
    nebius_timeout_seconds: float
    nebius_max_retries: int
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
            ai_fallback_enabled=_environment_bool("AI_FALLBACK_ENABLED", True),
            nebius_api_key=os.getenv("NEBIUS_API_KEY") or None,
            nebius_model=os.getenv(
                "NEBIUS_MODEL", "nvidia/Nemotron-3_5-Lightning"
            ),
            nebius_base_url=os.getenv(
                "NEBIUS_BASE_URL", "https://api.tokenfactory.nebius.com/v1/"
            ),
            nebius_context_window_tokens=int(
                os.getenv("NEBIUS_CONTEXT_WINDOW_TOKENS", "1048576")
            ),
            nebius_max_input_tokens=int(
                os.getenv("NEBIUS_MAX_INPUT_TOKENS", "65536")
            ),
            nebius_max_output_tokens=int(
                os.getenv("NEBIUS_MAX_OUTPUT_TOKENS", "4096")
            ),
            nebius_timeout_seconds=float(
                os.getenv("NEBIUS_TIMEOUT_SECONDS", "30")
            ),
            nebius_max_retries=int(os.getenv("NEBIUS_MAX_RETRIES", "2")),
            cors_origins=tuple(
                origin.strip()
                for origin in os.getenv(
                    "FRONTEND_ORIGIN", "http://localhost:5173"
                ).split(",")
                if origin.strip()
            ),
        )


settings = Settings.from_environment()
