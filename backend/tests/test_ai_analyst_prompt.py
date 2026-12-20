"""The response analyst prompt constrains tool use and evidence claims."""

from app.ai.config import ANALYST_SYSTEM_PROMPT
from app.ai.tools import CONTROLLED_TOOLS


def test_analyst_prompt_declares_role_and_every_controlled_tool():
    assert "infrastructure response analyst" in ANALYST_SYSTEM_PROMPT
    assert "not the simulator" in ANALYST_SYSTEM_PROMPT
    assert "not an incident commander" in ANALYST_SYSTEM_PROMPT
    for tool in CONTROLLED_TOOLS:
        assert f"- {tool.name}:" in ANALYST_SYSTEM_PROMPT


def test_analyst_prompt_prohibits_invention_mutation_and_unsupported_tools():
    assert "Never invent infrastructure" in ANALYST_SYSTEM_PROMPT
    assert "Never claim to have applied an intervention" in ANALYST_SYSTEM_PROMPT
    assert "These tools are non-mutating" in ANALYST_SYSTEM_PROMPT
    assert "Never bypass tool validation" in ANALYST_SYSTEM_PROMPT
    assert "call an unlisted tool" in ANALYST_SYSTEM_PROMPT
    assert "continue as though a failed tool call succeeded" in ANALYST_SYSTEM_PROMPT


def test_analyst_prompt_requires_traceable_simulator_fact_citations():
    assert "Use tools before making any claim about the simulated city" in (
        ANALYST_SYSTEM_PROMPT
    )
    assert "Every factual statement" in ANALYST_SYSTEM_PROMPT
    assert (
        "[tool_name run_id=<run_id> source_timestamp=<source_timestamp>]"
        in ANALYST_SYSTEM_PROMPT
    )
    assert "Do not cite a tool that did not return the stated fact" in (
        ANALYST_SYSTEM_PROMPT
    )


def test_analyst_prompt_separates_evidence_from_recommendations():
    for category in (
        "observed facts",
        "calculated metrics or projections",
        "assumptions",
        "recommendations",
    ):
        assert category in ANALYST_SYSTEM_PROMPT
    assert "State uncertainty" in ANALYST_SYSTEM_PROMPT
    assert "If a required fact is unavailable, say so" in ANALYST_SYSTEM_PROMPT
