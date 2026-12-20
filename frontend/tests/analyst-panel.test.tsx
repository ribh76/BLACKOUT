import assert from "node:assert/strict";
import test from "node:test";
import { JSDOM } from "jsdom";
import React, { act } from "react";

const dom = new JSDOM("<!doctype html><html><body></body></html>", {
  url: "http://localhost:5173/",
  pretendToBeVisual: true,
});
Object.assign(globalThis, {
  window: dom.window,
  document: dom.window.document,
  HTMLElement: dom.window.HTMLElement,
  Element: dom.window.Element,
  Node: dom.window.Node,
  IS_REACT_ACT_ENVIRONMENT: true,
});
const { createRoot } = await import("react-dom/client");
const { AnalystPanel } = await import("../src/AnalystPanel.tsx");

const citation = (tool_name: string, fact_path: string) => ({
  tool_name,
  run_id: "conversation-test",
  source_timestamp: "2026-07-15T14:00:00-07:00",
  fact_path,
});

const activities = [
  {
    sequence: 1,
    step: "inspect_city",
    tool_name: "get_city_status",
    result: {
      run_id: "conversation-test",
      source_timestamp: "2026-07-15T14:00:00-07:00",
      status: { node_count: 12, affected_population: 1000 },
    },
  },
  {
    sequence: 2,
    step: "identify_risk",
    tool_name: "get_risk_ranking",
    result: {
      run_id: "conversation-test",
      source_timestamp: "2026-07-15T14:00:00-07:00",
      ranking: { nodes: [{ node_id: "hospital-1", risk_score: 82.5 }] },
    },
  },
  {
    sequence: 3,
    step: "inspect_priority_node",
    tool_name: "inspect_node",
    result: {
      run_id: "conversation-test",
      source_timestamp: "2026-07-15T14:00:00-07:00",
      node: { id: "hospital-1", name: "Hospital 1", status: "CRITICAL" },
    },
  },
  {
    sequence: 4,
    step: "trace_dependencies",
    tool_name: "trace_dependencies",
    result: {
      run_id: "conversation-test",
      source_timestamp: "2026-07-15T14:00:00-07:00",
      path: { node_ids: ["substation-1", "hospital-1"] },
    },
  },
  {
    sequence: 5,
    step: "optimize_resources",
    tool_name: "optimize_resources",
    result: {
      run_id: "conversation-test",
      source_timestamp: "2026-07-15T14:00:00-07:00",
      plan: { selected_candidates: [{}] },
    },
  },
  {
    sequence: 6,
    step: "test_intervention",
    tool_name: "simulate_intervention",
    result: {
      run_id: "conversation-test",
      source_timestamp: "2026-07-15T14:00:00-07:00",
      simulation: { events: [{ kind: "INTERVENTION_COMPLETED" }] },
    },
  },
  {
    sequence: 7,
    step: "compare_outcomes",
    tool_name: "compare_scenarios",
    result: {
      run_id: "conversation-test",
      source_timestamp: "2026-07-15T14:00:00-07:00",
      comparison: { improvement: { system_risk: 37.62 } },
    },
  },
];

const investigation = {
  run_id: "conversation-test",
  source_timestamp: "2026-07-15T14:00:00-07:00",
  status: "completed",
  focus_node_id: "hospital-1",
  activities,
  recommendation: {
    decision: "recommend_plan",
    headline: "Recommend the validated response plan for human approval.",
    intervention_ids: ["repair-1"],
    statements: [
      {
        category: "observed_fact",
        text: "Hospital 1 depends on Substation 1.",
        citations: [citation("trace_dependencies", "path.node_ids")],
      },
      {
        category: "calculated_metric",
        text: "System risk improves by 37.62 points.",
        citations: [
          citation("compare_scenarios", "comparison.improvement.system_risk"),
        ],
      },
      {
        category: "assumption",
        text: "External conditions remain fixed.",
        citations: [citation("compare_scenarios", "comparison.assumptions")],
      },
      {
        category: "recommendation",
        text: "Submit the tested plan for human approval.",
        citations: [citation("optimize_resources", "plan.selected_candidates")],
      },
    ],
    uncertainty: "Limited to the synthetic scenario and simulation horizon.",
  },
};

const response = (body: unknown, ok = true, status = 200) =>
  ({
    ok,
    status,
    json: async () => body,
  }) as Response;

async function mount(fetchImpl: typeof fetch) {
  globalThis.fetch = fetchImpl;
  const container = document.createElement("div");
  document.body.append(container);
  const root = createRoot(container);
  await act(async () =>
    root.render(<AnalystPanel apiUrl="" scenarioId="scenario" />),
  );
  return {
    container,
    async cleanup() {
      await act(async () => root.unmount());
      container.remove();
    },
  };
}

async function click(element: Element | null) {
  assert.ok(element);
  await act(async () => {
    (element as HTMLElement).click();
    await Promise.resolve();
  });
}

function button(container: Element, label: string) {
  return (
    [...container.querySelectorAll("button")].find((item) =>
      item.textContent?.includes(label),
    ) ?? null
  );
}

async function setInput(input: HTMLInputElement, value: string) {
  await act(async () => {
    const setter = Object.getOwnPropertyDescriptor(
      dom.window.HTMLInputElement.prototype,
      "value",
    )?.set;
    setter?.call(input, value);
    input.dispatchEvent(new dom.window.Event("input", { bubbles: true }));
  });
}

test("shows loading, verified tool calls, and completion states", async () => {
  let resolve!: (value: ReturnType<typeof response>) => void;
  const pending = new Promise<ReturnType<typeof response>>((done) => {
    resolve = done;
  });
  const app = await mount((async () => pending) as typeof fetch);
  try {
    await click(button(app.container, "INVESTIGATE"));
    assert.equal(
      app.container.querySelector(".analyst-panel")?.getAttribute("data-state"),
      "loading",
    );
    assert.match(app.container.textContent ?? "", /Investigating the city/);

    await act(async () => {
      resolve(response(investigation));
      await pending;
      await Promise.resolve();
    });
    assert.equal(
      app.container.querySelector(".analyst-panel")?.getAttribute("data-state"),
      "tool_call",
    );
    assert.match(app.container.textContent ?? "", /7 tool calls/);
    assert.match(app.container.textContent ?? "", /trace_dependencies/);
    assert.doesNotMatch(app.container.textContent ?? "", /human approval\./);

    await click(button(app.container, "VIEW EVIDENCE"));
    assert.equal(
      app.container.querySelector(".analyst-panel")?.getAttribute("data-state"),
      "completion",
    );
    assert.match(app.container.textContent ?? "", /Observed facts/);
    assert.match(app.container.textContent ?? "", /Calculated metrics/);
    assert.match(app.container.textContent ?? "", /Assumptions/);
    assert.ok(
      app.container.querySelector('[aria-label="Simulator citations"]'),
    );
  } finally {
    await app.cleanup();
  }
});

test("refuses mutation requests without calling the API", async () => {
  let calls = 0;
  const app = await mount((async () => {
    calls += 1;
    return response(investigation) as Response;
  }) as typeof fetch);
  try {
    const input =
      app.container.querySelector<HTMLInputElement>("#analyst-question");
    assert.ok(input);
    await setInput(input, "Apply the intervention plan now");
    await click(button(app.container, "INVESTIGATE"));
    assert.equal(calls, 0);
    assert.equal(
      app.container.querySelector(".analyst-panel")?.getAttribute("data-state"),
      "refusal",
    );
    assert.match(app.container.textContent ?? "", /cannot apply interventions/);
  } finally {
    await app.cleanup();
  }
});

test("renders a bounded backend refusal for unsupported questions", async () => {
  let submittedQuestion = "";
  const app = await mount((async (_input, init) => {
    submittedQuestion = JSON.parse(String(init?.body)).question;
    return response({
      status: "refused",
      reason_code: "unsupported_topic",
      message:
        "That question is outside the controlled infrastructure simulation.",
      supported_topics: ["current infrastructure risk"],
      activities: [],
    });
  }) as typeof fetch);
  try {
    const input =
      app.container.querySelector<HTMLInputElement>("#analyst-question");
    assert.ok(input);
    await setInput(input, "Who will win the election?");
    await click(button(app.container, "INVESTIGATE"));
    await act(async () => Promise.resolve());
    assert.equal(submittedQuestion, "Who will win the election?");
    assert.equal(
      app.container.querySelector(".analyst-panel")?.getAttribute("data-state"),
      "refusal",
    );
    assert.match(
      app.container.textContent ?? "",
      /outside the controlled infrastructure simulation/,
    );
    assert.doesNotMatch(app.container.textContent ?? "", /election (will|is)/i);
  } finally {
    await app.cleanup();
  }
});

test("shows a recoverable error state", async () => {
  const app = await mount(
    (async () =>
      response(
        { detail: "Analyst unavailable" },
        false,
        503,
      ) as Response) as typeof fetch,
  );
  try {
    await click(button(app.container, "INVESTIGATE"));
    await act(async () => Promise.resolve());
    assert.equal(
      app.container.querySelector(".analyst-panel")?.getAttribute("data-state"),
      "error",
    );
    assert.match(app.container.textContent ?? "", /Analyst unavailable/);
    assert.ok(button(app.container, "Start a new investigation"));
  } finally {
    await app.cleanup();
  }
});
