"""Select the configured AI provider without leaking vendor details to callers."""

from typing import Any

from app.ai.anthropic import AnthropicProvider
from app.ai.config import AI_FALLBACKS, AI_PROMPTS, AIRequestConfig
from app.ai.fake import FakeAIProvider
from app.ai.fallback import DeterministicFallbackProvider, UnavailableAIProvider
from app.ai.nebius_nemotron import NebiusNemotronProvider
from app.ai.provider import AIProvider
from app.ai.resilience import ResilientAIProvider
from app.core.config import Settings, settings


class AIProviderConfigurationError(ValueError):
    """The selected provider cannot be constructed from current settings."""


def create_ai_provider(
    configuration: Settings = settings, *, client: Any | None = None
) -> AIProvider:
    fallback = DeterministicFallbackProvider(AI_FALLBACKS)

    def with_resilience(primary: AIProvider) -> AIProvider:
        configured_fallback = (
            fallback if configuration.ai_fallback_enabled else None
        )
        return ResilientAIProvider(primary, configured_fallback)

    if configuration.ai_provider == "fake":
        return with_resilience(FakeAIProvider())
    if configuration.ai_provider in {"disabled", "none", "off"}:
        return with_resilience(UnavailableAIProvider("disabled"))
    if configuration.ai_provider in {"nebius", "nebius_nemotron"}:
        if not configuration.nebius_api_key:
            if configuration.ai_fallback_enabled:
                return with_resilience(UnavailableAIProvider("nebius_nemotron"))
            raise AIProviderConfigurationError(
                "NEBIUS_API_KEY is required when AI_PROVIDER=nebius"
            )
        return with_resilience(
            NebiusNemotronProvider(
                api_key=configuration.nebius_api_key,
                base_url=configuration.nebius_base_url,
                request_config=AIRequestConfig(
                    model=configuration.nebius_model,
                    max_tokens=configuration.nebius_max_output_tokens,
                    timeout_seconds=configuration.nebius_timeout_seconds,
                    max_retries=configuration.nebius_max_retries,
                ),
                context_window_tokens=configuration.nebius_context_window_tokens,
                max_input_tokens=configuration.nebius_max_input_tokens,
                prompts=AI_PROMPTS,
                client=client,
            )
        )
    if configuration.ai_provider == "anthropic":
        if not configuration.anthropic_api_key:
            if configuration.ai_fallback_enabled:
                return with_resilience(UnavailableAIProvider("anthropic"))
            raise AIProviderConfigurationError(
                "ANTHROPIC_API_KEY is required when AI_PROVIDER=anthropic"
            )
        return with_resilience(
            AnthropicProvider(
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
        )
    raise AIProviderConfigurationError(
        f"Unsupported AI provider {configuration.ai_provider!r}"
    )
