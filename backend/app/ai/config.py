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


@dataclass(frozen=True)
class AIFallbackConfig:
    analysis_summary: str
    cascade_explanation: str
    intervention_explanation: str
    response_plan_explanation: str
    evidence_statement: str
    uncertainty: str
    alert_headline: str
    alert_message: str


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

AI_FALLBACKS = AIFallbackConfig(
    analysis_summary=(
        "AI analysis is unavailable. Deterministic state: {node_count} nodes, "
        "{impaired_count} impaired nodes, and {risk_count} calculated risk scores."
    ),
    cascade_explanation=(
        "AI explanation is unavailable. The supplied deterministic cascade from "
        "{source_node_id} contains {step_count} recorded dependency steps."
    ),
    intervention_explanation=(
        "AI explanation is unavailable. Intervention {intervention_id} targets "
        "{target_node_id} with {effect_count} supplied deterministic effects."
    ),
    response_plan_explanation=(
        "AI explanation is unavailable. The deterministic plan contains "
        "{action_count} actions over a {horizon_minutes}-minute horizon."
    ),
    evidence_statement=(
        "This fallback uses only the validated deterministic input supplied by "
        "Blackout."
    ),
    uncertainty="No model-generated inference is included in this fallback.",
    alert_headline="{node_name}: {status}",
    alert_message=(
        "Deterministic state reports {node_name} ({node_id}) as {status}."
    ),
)
