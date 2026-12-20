"""Apply deterministic fallback behavior to recoverable provider failures."""

import logging
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

from app.ai.errors import (
    AIProviderError,
    AIProviderMalformedOutputError,
    AIProviderTimeoutError,
    AIProviderUnavailableError,
)
from app.ai.provider import AIProvider
from app.ai.schemas import (
    AIRequest,
    AlertGenerationInput,
    AlertGenerationOutput,
    CascadeExplanationInput,
    ExplanationOutput,
    InterventionExplanationInput,
    ResponsePlanExplanationInput,
    ScenarioAnalysisInput,
    ScenarioAnalysisOutput,
)

logger = logging.getLogger("app.ai.requests")
ResultT = TypeVar("ResultT")


class ResilientAIProvider(AIProvider):
    def __init__(self, primary: AIProvider, fallback: AIProvider | None) -> None:
        self.primary = primary
        self.fallback = fallback

    @property
    def provider_name(self) -> str:
        return self.primary.provider_name

    def _log(self, purpose: str, status: str, run_id: str) -> None:
        logger.info(
            "ai_provider_request",
            extra={
                "provider_name": self.provider_name,
                "request_purpose": purpose,
                "status": status,
                "run_id": run_id,
            },
        )

    @staticmethod
    def _failure_status(error: AIProviderError) -> str:
        if isinstance(error, AIProviderTimeoutError):
            return "timeout"
        if isinstance(error, AIProviderMalformedOutputError):
            return "malformed_output"
        if isinstance(error, AIProviderUnavailableError):
            return "provider_unavailable"
        return "provider_error"

    async def _execute(
        self,
        purpose: str,
        request: AIRequest,
        primary_call: Callable[[Any], Awaitable[ResultT]],
        fallback_call: Callable[[Any], Awaitable[ResultT]] | None,
    ) -> ResultT:
        try:
            result = await primary_call(request)
        except AIProviderError as error:
            failure = self._failure_status(error)
            if fallback_call is None:
                self._log(purpose, failure, request.run_id)
                raise
            try:
                result = await fallback_call(request)
            except Exception:
                self._log(purpose, "fallback_error", request.run_id)
                raise
            self._log(purpose, f"fallback_{failure}", request.run_id)
            return result
        except Exception:
            self._log(purpose, "error", request.run_id)
            raise
        self._log(purpose, "success", request.run_id)
        return result

    async def analyze_scenario(
        self, request: ScenarioAnalysisInput
    ) -> ScenarioAnalysisOutput:
        return await self._execute(
            "scenario_analysis",
            request,
            self.primary.analyze_scenario,
            self.fallback.analyze_scenario if self.fallback else None,
        )

    async def explain_cascade(
        self, request: CascadeExplanationInput
    ) -> ExplanationOutput:
        return await self._execute(
            "cascade_explanation",
            request,
            self.primary.explain_cascade,
            self.fallback.explain_cascade if self.fallback else None,
        )

    async def explain_intervention(
        self, request: InterventionExplanationInput
    ) -> ExplanationOutput:
        return await self._execute(
            "intervention_explanation",
            request,
            self.primary.explain_intervention,
            self.fallback.explain_intervention if self.fallback else None,
        )

    async def explain_response_plan(
        self, request: ResponsePlanExplanationInput
    ) -> ExplanationOutput:
        return await self._execute(
            "response_plan_explanation",
            request,
            self.primary.explain_response_plan,
            self.fallback.explain_response_plan if self.fallback else None,
        )

    async def generate_alerts(
        self, request: AlertGenerationInput
    ) -> AlertGenerationOutput:
        return await self._execute(
            "alert_generation",
            request,
            self.primary.generate_alerts,
            self.fallback.generate_alerts if self.fallback else None,
        )
