"""Central configuration for provider prompts and request instructions."""

from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping


@dataclass(frozen=True)
class AIRequestConfig:
    model: str
    max_tokens: int
    timeout_seconds: float
    max_retries: int

    def __post_init__(self) -> None:
        if not self.model.strip():
            raise ValueError("AI model cannot be blank")
        if self.max_tokens <= 0:
            raise ValueError("AI token limit must be positive")
        if self.timeout_seconds <= 0:
            raise ValueError("AI timeout must be positive")
        if self.max_retries < 0:
            raise ValueError("AI retry limit cannot be negative")


@dataclass(frozen=True)
class AIPromptConfig:
    system: str
    tasks: Mapping[str, str]

    def task_for(self, purpose: str) -> str:
        try:
            return self.tasks[purpose]
        except KeyError as exc:
            raise ValueError(f"No AI prompt configured for {purpose!r}") from exc


AI_PROMPTS = AIPromptConfig(
    system="""You are Blackout's infrastructure response analyst.
Use only facts in the supplied JSON. Never invent assets, events, metrics, causes,
or outcomes. Distinguish observed facts from interpretation. Keep evidence tied to
the supplied node IDs and state uncertainty explicitly. Return the requested
structured output and no additional text.""",
    tasks=MappingProxyType(
        {
            "scenario_analysis": (
                "Analyze current infrastructure conditions, highest risks, and "
                "likely operational consequences."
            ),
            "cascade_explanation": (
                "Explain the supplied dependency cascade in causal order."
            ),
            "intervention_explanation": (
                "Explain the supplied intervention, its measured effects, and "
                "limitations."
            ),
            "response_plan_explanation": (
                "Explain why the supplied response plan helps, including tradeoffs "
                "and remaining risk."
            ),
            "alert_generation": (
                "Generate concise operational alerts from the supplied current "
                "state."
            ),
        }
    ),
)
