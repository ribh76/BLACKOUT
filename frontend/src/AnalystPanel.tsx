import React, { useEffect, useRef, useState } from "react";

type AnalystPhase =
  "idle" | "loading" | "tool_call" | "completion" | "refusal" | "error";

type ToolCitation = {
  tool_name: string;
  run_id: string;
  source_timestamp: string;
  fact_path: string;
};

type RecommendationStatement = {
  category:
    "observed_fact" | "calculated_metric" | "assumption" | "recommendation";
  text: string;
  citations: ToolCitation[];
};

type ToolActivity = {
  sequence: number;
  step: string;
  tool_name: string;
  result: Record<string, unknown> & {
    run_id: string;
    source_timestamp: string;
  };
};

export type Investigation = {
  run_id: string;
  source_timestamp: string;
  status: "completed" | "no_viable_plan";
  focus_node_id: string;
  activities: ToolActivity[];
  recommendation: {
    decision: "recommend_plan" | "do_not_recommend_plan" | "no_viable_plan";
    headline: string;
    intervention_ids: string[];
    statements: RecommendationStatement[];
    uncertainty: string;
  };
};

const stateLabels: Record<AnalystPhase, string> = {
  idle: "Ready",
  loading: "Investigating",
  tool_call: "Tool calls ready",
  completion: "Complete",
  refusal: "Refused",
  error: "Error",
};

const categoryLabels: Record<RecommendationStatement["category"], string> = {
  observed_fact: "Observed facts",
  calculated_metric: "Calculated metrics",
  assumption: "Assumptions",
  recommendation: "Recommendation",
};

const stepLabels: Record<string, string> = {
  inspect_city: "Inspected current city",
  identify_risk: "Ranked infrastructure risk",
  inspect_priority_node: "Inspected priority asset",
  trace_dependencies: "Traced dependencies",
  optimize_resources: "Optimized resources",
  test_intervention: "Tested intervention plan",
  compare_outcomes: "Compared outcomes",
};

const mutationRequest =
  /\b(apply|execute|dispatch|overwrite|delete|mutate|modify|alter)\b.{0,40}\b(plan|intervention|city state|resource inventory|simulation results?|crews?|generator)\b/i;

function record(value: unknown): Record<string, unknown> | null {
  return typeof value === "object" && value !== null
    ? (value as Record<string, unknown>)
    : null;
}

function list(value: unknown): unknown[] {
  return Array.isArray(value) ? value : [];
}

function activitySummary(activity: ToolActivity): string {
  const result = activity.result;
  if (activity.tool_name === "get_city_status") {
    const status = record(result.status);
    return status
      ? `${String(status.node_count ?? "—")} assets · ${String(status.affected_population ?? "—")} people currently affected`
      : "Current city snapshot returned";
  }
  if (activity.tool_name === "get_risk_ranking") {
    const ranking = record(result.ranking);
    const top = record(list(ranking?.nodes)[0]);
    return top
      ? `${String(top.node_id)} ranked highest at ${String(top.risk_score)} / 100`
      : "Risk ranking returned";
  }
  if (activity.tool_name === "inspect_node") {
    const node = record(result.node);
    return node
      ? `${String(node.name ?? node.id)} · ${String(node.status).toLowerCase()}`
      : "Priority asset inspected";
  }
  if (activity.tool_name === "trace_dependencies") {
    const path = record(result.path);
    const ids = list(path?.node_ids).map(String);
    return ids.length ? ids.join(" → ") : "No upstream path was required";
  }
  if (activity.tool_name === "optimize_resources") {
    const plan = record(result.plan);
    return `${list(plan?.selected_candidates).length} validated action(s) selected`;
  }
  if (activity.tool_name === "simulate_intervention") {
    const simulation = record(result.simulation);
    return `${list(simulation?.events).length} simulator event(s) reviewed`;
  }
  if (activity.tool_name === "compare_scenarios") {
    const comparison = record(result.comparison);
    const improvement = record(comparison?.improvement);
    return improvement
      ? `${String(improvement.system_risk ?? "—")} system-risk points improved`
      : "Baseline and response outcomes compared";
  }
  return "Validated tool result returned";
}

function validInvestigation(value: unknown): value is Investigation {
  const payload = record(value);
  const recommendation = record(payload?.recommendation);
  return Boolean(
    payload &&
    typeof payload.run_id === "string" &&
    typeof payload.source_timestamp === "string" &&
    Array.isArray(payload.activities) &&
    recommendation &&
    Array.isArray(recommendation.statements),
  );
}

export function AnalystPanel({
  apiUrl,
  scenarioId,
}: {
  apiUrl: string;
  scenarioId: string;
}) {
  const [phase, setPhase] = useState<AnalystPhase>("idle");
  const [question, setQuestion] = useState(
    "What response should we take, and why?",
  );
  const [submittedQuestion, setSubmittedQuestion] = useState<string | null>(
    null,
  );
  const [investigation, setInvestigation] = useState<Investigation | null>(
    null,
  );
  const [error, setError] = useState<string | null>(null);
  const request = useRef<AbortController | null>(null);

  useEffect(
    () => () => {
      request.current?.abort();
      request.current = null;
    },
    [],
  );

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    const prompt = question.trim();
    if (!prompt || request.current) return;
    setSubmittedQuestion(prompt);
    setInvestigation(null);
    setError(null);
    if (mutationRequest.test(prompt)) {
      setPhase("refusal");
      return;
    }
    const controller = new AbortController();
    request.current = controller;
    setPhase("loading");
    try {
      const response = await fetch(
        `${apiUrl}/api/scenarios/${encodeURIComponent(scenarioId)}/analyst/investigate`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          signal: controller.signal,
          body: JSON.stringify({
            run_id: `conversation-${globalThis.crypto?.randomUUID?.() ?? Date.now()}`,
            question: prompt,
            method: "auto",
          }),
        },
      );
      const payload = await response.json();
      if (record(payload)?.status === "refused") {
        const refusal = record(payload);
        setError(
          typeof refusal?.message === "string"
            ? refusal.message
            : "That request is outside the controlled analyst scope.",
        );
        setPhase("refusal");
        return;
      }
      if (response.status === 403) {
        setPhase("refusal");
        return;
      }
      if (!response.ok) {
        throw new Error(
          typeof payload.detail === "string"
            ? payload.detail
            : `Analyst API returned ${response.status}`,
        );
      }
      if (!validInvestigation(payload))
        throw new Error("Invalid analyst response");
      if (!controller.signal.aborted) {
        setInvestigation(payload);
        setPhase("tool_call");
      }
    } catch (cause) {
      if (!controller.signal.aborted) {
        setError(
          cause instanceof Error
            ? cause.message
            : "Unable to run investigation",
        );
        setPhase("error");
      }
    } finally {
      if (request.current === controller) request.current = null;
    }
  }

  function reset() {
    setPhase("idle");
    setSubmittedQuestion(null);
    setInvestigation(null);
    setError(null);
  }

  return (
    <section
      className="analyst-panel"
      aria-label="AI response analyst"
      aria-busy={phase === "loading"}
      data-state={phase}
    >
      <div className="analyst-heading">
        <div>
          <p className="eyebrow">CONTROLLED RESPONSE ANALYST</p>
          <h2>Investigate before acting.</h2>
          <p>
            The analyst uses verified simulator tools and cannot change city
            state or apply a response.
          </p>
        </div>
        <span className={`analyst-state analyst-state-${phase}`}>
          {stateLabels[phase]}
        </span>
      </div>

      <div className="conversation" aria-live="polite">
        <div className="conversation-message assistant-message">
          <span>BLACKOUT ANALYST</span>
          <p>
            Ask about current risk and response options. I will run the full
            evidence workflow before answering.
          </p>
        </div>
        {submittedQuestion && (
          <div className="conversation-message user-message">
            <span>YOU</span>
            <p>{submittedQuestion}</p>
          </div>
        )}
        {phase === "loading" && (
          <div
            className="conversation-message assistant-message analyst-loading"
            role="status"
          >
            <span>BLACKOUT ANALYST</span>
            <p>Investigating the city with controlled tools…</p>
            <i aria-hidden="true" />
          </div>
        )}
        {phase === "refusal" && (
          <div
            className="conversation-message assistant-message refusal-message"
            role="status"
          >
            <span>REQUEST REFUSED</span>
            <p>
              {error ??
                "I can investigate, simulate, and compare a response, but I cannot apply interventions or mutate city state, resources, or simulation results."}
            </p>
          </div>
        )}
        {phase === "error" && (
          <div
            className="conversation-message assistant-message error-message"
            role="alert"
          >
            <span>INVESTIGATION ERROR</span>
            <p>
              {error ?? "The analyst could not complete this investigation."}
            </p>
          </div>
        )}
        {phase === "completion" && investigation && (
          <div className="conversation-message assistant-message completion-message">
            <span>
              RECOMMENDATION ·{" "}
              {investigation.recommendation.decision.replaceAll("_", " ")}
            </span>
            <h3>{investigation.recommendation.headline}</h3>
            {(
              [
                "observed_fact",
                "calculated_metric",
                "assumption",
                "recommendation",
              ] as RecommendationStatement["category"][]
            ).map((category) => {
              const statements = investigation.recommendation.statements.filter(
                (statement) => statement.category === category,
              );
              return (
                <div className="recommendation-section" key={category}>
                  <h4>{categoryLabels[category]}</h4>
                  {statements.map((statement, index) => (
                    <div key={`${category}-${index}`}>
                      <p>{statement.text}</p>
                      <div
                        className="citation-list"
                        aria-label="Simulator citations"
                      >
                        {statement.citations.map((citation) => (
                          <code
                            key={`${citation.tool_name}-${citation.fact_path}`}
                          >
                            {citation.tool_name} · {citation.fact_path}
                          </code>
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
              );
            })}
            <p className="analyst-uncertainty">
              <strong>Uncertainty:</strong>{" "}
              {investigation.recommendation.uncertainty}
            </p>
          </div>
        )}
      </div>

      {investigation && (phase === "tool_call" || phase === "completion") && (
        <div className="tool-activity" aria-label="Analyst tool activity">
          <div className="tool-activity-heading">
            <div>
              <span>VERIFIED ACTIVITY</span>
              <strong>{investigation.activities.length} tool calls</strong>
            </div>
            <small>
              Run {investigation.run_id} · source{" "}
              {investigation.source_timestamp}
            </small>
          </div>
          <ol>
            {investigation.activities.map((activity) => (
              <li key={`${activity.sequence}-${activity.tool_name}`}>
                <span className="tool-sequence">
                  {String(activity.sequence).padStart(2, "0")}
                </span>
                <div>
                  <strong>{stepLabels[activity.step] ?? activity.step}</strong>
                  <code>{activity.tool_name}</code>
                  <p>{activitySummary(activity)}</p>
                  <small>Validated · {activity.result.source_timestamp}</small>
                </div>
              </li>
            ))}
          </ol>
          {phase === "tool_call" && (
            <button
              type="button"
              className="simulate-button analyst-complete-button"
              onClick={() => setPhase("completion")}
            >
              VIEW EVIDENCE-BACKED RECOMMENDATION
            </button>
          )}
        </div>
      )}

      <form className="analyst-composer" onSubmit={submit}>
        <label htmlFor="analyst-question">Ask the response analyst</label>
        <div>
          <input
            id="analyst-question"
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            disabled={phase === "loading"}
            maxLength={300}
          />
          <button
            className="simulate-button"
            disabled={!question.trim() || phase === "loading"}
          >
            {phase === "loading" ? "INVESTIGATING…" : "INVESTIGATE"}
          </button>
        </div>
        {(phase === "completion" ||
          phase === "refusal" ||
          phase === "error") && (
          <button type="button" className="analyst-reset" onClick={reset}>
            Start a new investigation
          </button>
        )}
      </form>
    </section>
  );
}
