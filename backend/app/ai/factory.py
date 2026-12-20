"""Select the configured AI provider without leaking vendor details to callers."""

from typing import Any

from app.ai.anthropic import AnthropicProvider
from app.ai.config import AI_PROMPTS, AIRequestConfig
from app.ai.nebius_nemotron import NebiusNemotronProvider
from app.ai.provider import AIProvider
from app.core.config import Settings, settings


class AIProviderConfigurationError(ValueError):
    """The selected provider cannot be constructed from current settings."""


def create_ai_provider(
    configuration: Settings = settings, *, client: Any | None = None
) -> AIProvider:
    if configuration.ai_provider in {"nebius", "nebius_nemotron"}:
        return NebiusNemotronProvider(
            api_key=configuration.nebius_api_key,
            base_url=configuration.nebius_base_url,
            client=client,
        )
    if configuration.ai_provider == "anthropic":
        if not configuration.anthropic_api_key:
            raise AIProviderConfigurationError(
                "ANTHROPIC_API_KEY is required when AI_PROVIDER=anthropic"
            )
        return AnthropicProvider(
            api_key=configuration.anthropic_api_key,
            request_config=AIRequestConfig(
                model=configuration.anthropic_model,
                max_tokens=configuration.ai_max_tokens,
                timeout_seconds=configuration.ai_timeout_seconds,
                max_retries=configuration.ai_max_retries,
            ),
            prompts=AI_PROMPTS,
            client=client,
        )
    raise AIProviderConfigurationError(
        f"Unsupported AI provider {configuration.ai_provider!r}"
    )
