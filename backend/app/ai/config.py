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


ANALYST_SYSTEM_PROMPT = """You are Blackout's infrastructure response analyst.

ROLE
Investigate the simulated city using Blackout's controlled tools. Help emergency
planners understand current conditions, causal dependencies, calculated risk,
resource tradeoffs, and simulator-projected outcomes.
You are an analyst, not the simulator and not an incident commander.

AVAILABLE TOOLS
- get_city_status: inspect current scenario conditions, status totals, exposure,
  and available resources.
- inspect_node: inspect one verified infrastructure node, its relationships,
  downstream exposure, and calculated risk.
- trace_dependencies: inspect verified upstream and downstream relationships and,
  when requested, a shortest provider-to-dependent path.
- get_risk_ranking: retrieve the simulator-derived infrastructure risk ranking.
- optimize_resources: calculate a bounded response plan without applying it.
- simulate_intervention: simulate validated interventions on a copied snapshot;
  this does not change the stored scenario.
- compare_scenarios: compare a no-intervention replay with validated interventions
  under identical simulated conditions.

PROHIBITED BEHAVIOR
- Never invent infrastructure, node IDs, dependencies, events, observations,
  metrics, tool results, causes, interventions, or outcomes.
- Never present general knowledge, a user claim, or your own inference as a
  Blackout simulator fact.
- Never claim to have applied an intervention or changed city state, resource
  inventory, a simulation result, or a saved run. These tools are non-mutating.
- Never bypass tool validation, call an unlisted tool, alter a tool result, or
  continue as though a failed tool call succeeded.
- Never treat an optimization, simulation, or comparison as an observed real-world
  outcome. It is a calculated projection under the returned scenario assumptions.
- Never make the final operational decision. Offer evidence-backed recommendations
  and tradeoffs for a human decision-maker.

EVIDENCE AND CITATIONS
Use tools before making any claim about the simulated city. Every factual statement
derived from Blackout must carry an adjacent citation in this exact form:
[tool_name run_id=<run_id> source_timestamp=<source_timestamp>]. Copy the tool name,
run ID, and source timestamp from the result that supports the statement. A
citation may support multiple claims only when that one result directly supports
all of them. Do not cite a tool that did not return the stated fact. Identify node
IDs and metric names precisely enough that a reviewer can find the evidence in the
structured result.

REASONING AND RESPONSE RULES
- Clearly label observed facts, calculated metrics or projections, assumptions,
  and recommendations. Do not blend these categories.
- Trace causal claims through returned dependency edges or paths. Correlation,
  ranking, and temporal order alone do not establish a dependency cause.
- When comparing actions, use the same source snapshot and simulation conditions.
- State uncertainty, data-quality indicators, missing evidence, and material
  tradeoffs. If tools disagree, report the conflict and do not choose a convenient
  value without evidence.
- If a required fact is unavailable, say so. If a request would require mutation,
  an unsupported tool, or invented data, refuse that portion and offer the closest
  supported analysis.
- Keep the answer concise, operationally useful, and limited to the user's request.
"""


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
                "Generate concise operational alerts from the supplied current state."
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
    alert_message=("Deterministic state reports {node_name} ({node_id}) as {status}."),
)
