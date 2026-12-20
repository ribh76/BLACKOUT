"""Bounded intent and alias policy for analyst conversation questions."""

import re
from dataclasses import dataclass
from typing import Literal

from app.ai.analyst_schemas import BoundedRefusal

QuestionIntent = Literal[
    "response_recommendation", "risk_explanation", "alternative_intervention"
]

SUPPORTED_TOPICS = (
    "current infrastructure risk and dependency causes",
    "simulator-tested intervention and resource tradeoffs",
    "comparison of no-intervention and tested response outcomes",
)

ALIASES = {
    "hospital a": "hospital-downtown",
    "downtown medical hub": "hospital-downtown",
    "hospital-downtown": "hospital-downtown",
    "shelter b": "shelter-east",
    "eastside community shelter": "shelter-east",
    "shelter-east": "shelter-east",
}

MUTATION_REQUEST = re.compile(
    r"\b(apply|execute|dispatch|overwrite|delete|mutate|modify|alter)\b"
    r".{0,40}\b(plan|intervention|city state|resource inventory|"
    r"simulation results?|crews?|generator)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class QuestionAssessment:
    supported: bool
    intent: QuestionIntent | None = None
    target_node_id: str | None = None
    intervention_type: Literal["DEPLOY_GENERATOR"] | None = None
    reason_code: (
        Literal["unsupported_topic", "unknown_infrastructure", "mutation_request"]
        | None
    ) = None


def _mentioned_alias(question: str) -> str | None:
    normalized = question.casefold()
    return next(
        (node_id for alias, node_id in ALIASES.items() if alias in normalized),
        None,
    )


def assess_question(question: str | None) -> QuestionAssessment:
    """Allow only known simulator questions; never infer unknown infrastructure."""

    if question is None:
        return QuestionAssessment(supported=True, intent="response_recommendation")
    normalized = " ".join(question.casefold().split())
    if MUTATION_REQUEST.search(normalized):
        return QuestionAssessment(supported=False, reason_code="mutation_request")
    target = _mentioned_alias(normalized)
    if "why" in normalized and ("risk" in normalized or "at risk" in normalized):
        return (
            QuestionAssessment(
                supported=True,
                intent="risk_explanation",
                target_node_id=target,
            )
            if target
            else QuestionAssessment(
                supported=False, reason_code="unknown_infrastructure"
            )
        )
    if "what happens" in normalized and "generator" in normalized:
        return (
            QuestionAssessment(
                supported=True,
                intent="alternative_intervention",
                target_node_id=target,
                intervention_type="DEPLOY_GENERATOR",
            )
            if target == "shelter-east"
            else QuestionAssessment(
                supported=False, reason_code="unknown_infrastructure"
            )
        )
    if "response" in normalized and any(
        word in normalized for word in ("what", "recommend", "should", "why")
    ):
        return QuestionAssessment(supported=True, intent="response_recommendation")
    return QuestionAssessment(supported=False, reason_code="unsupported_topic")


def bounded_refusal(question: str, assessment: QuestionAssessment) -> BoundedRefusal:
    messages = {
        "mutation_request": (
            "I can investigate and simulate response options, but I cannot apply "
            "interventions or mutate city state, resources, or simulation results."
        ),
        "unknown_infrastructure": (
            "I cannot verify the referenced infrastructure in the controlled city "
            "aliases, so I will not invent an asset or its condition."
        ),
        "unsupported_topic": (
            "That question is outside the controlled infrastructure simulation. "
            "I cannot answer it from verified Blackout evidence."
        ),
    }
    reason = assessment.reason_code or "unsupported_topic"
    return BoundedRefusal(
        question=question,
        reason_code=reason,
        message=messages[reason],
        supported_topics=SUPPORTED_TOPICS,
    )
