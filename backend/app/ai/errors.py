"""Provider-neutral failures used by retry and fallback handling."""


class AIProviderError(RuntimeError):
    """A recoverable provider-boundary failure."""


class AIProviderTimeoutError(AIProviderError):
    """The provider did not respond within the configured deadline."""


class AIProviderMalformedOutputError(AIProviderError):
    """The provider response did not satisfy the requested output schema."""


class AIProviderUnavailableError(AIProviderError):
    """The configured provider cannot currently serve the request."""
