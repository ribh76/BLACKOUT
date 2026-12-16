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
  SVGElement: dom.window.SVGElement,
  Element: dom.window.Element,
  Node: dom.window.Node,
  requestAnimationFrame: dom.window.requestAnimationFrame.bind(dom.window),
  cancelAnimationFrame: dom.window.cancelAnimationFrame.bind(dom.window),
  IS_REACT_ACT_ENVIRONMENT: true,
});
Object.defineProperty(globalThis, "navigator", {
  value: dom.window.navigator,
  configurable: true,
});
Object.defineProperty(dom.window.HTMLElement.prototype, "clientWidth", {
  get: () => 800,
});
Object.defineProperty(dom.window.HTMLElement.prototype, "clientHeight", {
  get: () => 520,
});
const { createRoot } = await import("react-dom/client");
const { App } = await import("../src/App.tsx");

const node = (id: string, type = "SUBSTATION", status = "OPERATIONAL") => ({
  id,
  name: id === "hub" ? "Grid hub" : "East neighborhood",
  type,
  status,
  coordinates: { latitude: id === "hub" ? 37.33 : 37.35, longitude: -121.89 },
  criticality: 0.9,
  population_served: id === "hub" ? 1000 : 1200,
  backup_remaining: 10,
  backup_capacity: 10,
  current_load: 80,
});
const originalNodes = [node("hub"), node("east", "NEIGHBORHOOD")];
const riskNode = (
  id: string,
  risk: number,
  impact: number,
  priority: number,
) => ({
  node_id: id,
  name: id === "hub" ? "Grid hub" : "East neighborhood",
  type: id === "hub" ? "SUBSTATION" : "NEIGHBORHOOD",
  status: "OPERATIONAL",
  impact_score: impact,
  failure_probability: risk / impact,
  risk_score: risk,
  operational_priority: priority,
  time_to_failure_minutes: id === "hub" ? 30 : null,
  direct_dependents: id === "hub" ? 1 : 0,
  downstream_dependents: id === "hub" ? 1 : 0,
  downstream_node_ids: id === "hub" ? ["east"] : [],
  primary_drivers: ["criticality", "human exposure"],
  quality_indicators: [
    "synthetic_city_data",
    "uncalibrated_failure_likelihood",
  ],
});
const riskRanking = {
  scenario_id: "extreme-heat-grid-failure",
  simulation_time: "2026-07-15T14:00:00-07:00",
  count: 2,
  nodes: [riskNode("hub", 20, 80, 30), riskNode("east", 40, 50, 70)],
};
const cascade = {
  node_id: "hub",
  provider_edges: [
    {
      provider_id: "upstream-generator",
      dependent_id: "hub",
      dependency_type: "SUPPLY",
      weight: 0.8,
      failure_delay_minutes: 10,
    },
  ],
  dependent_edges: [
    {
      provider_id: "hub",
      dependent_id: "east",
      dependency_type: "POWER",
      weight: 0.9,
      failure_delay_minutes: 15,
    },
  ],
  downstream_tree: [
    {
      node_id: "east",
      parent_id: "hub",
      depth: 1,
      edge: {
        provider_id: "hub",
        dependent_id: "east",
        dependency_type: "POWER",
        weight: 0.9,
        failure_delay_minutes: 15,
      },
    },
    {
      node_id: "clinic",
      parent_id: "east",
      depth: 2,
      edge: {
        provider_id: "east",
        dependent_id: "clinic",
        dependency_type: "ACCESS",
        weight: 0.7,
        failure_delay_minutes: 30,
      },
    },
  ],
  impact: { affected_population: 1200, critical_facility_count: 0 },
};
const leafCascade = {
  node_id: "east",
  provider_edges: cascade.dependent_edges,
  dependent_edges: [],
  downstream_tree: [],
  impact: { affected_population: 0, critical_facility_count: 0 },
};
const snapshot = {
  city: "San Jose",
  data_notice: "Synthetic data",
  count: 2,
  capacity_units: { SUBSTATION: "MW", NEIGHBORHOOD: "residents" },
  nodes: originalNodes,
};
const event = (
  elapsed_minutes: number,
  node_id: string,
  old_status: string,
  new_status: string,
) => ({
  elapsed_minutes,
  time: "2026-07-15T14:00:00-07:00",
  kind: "STATUS_TRANSITION",
  node_id,
  old_status,
  new_status,
  cause: "GRID_PRESSURE",
  explanation: "Grid pressure spread.",
});
const result = {
  scenario_id: "extreme-heat-grid-failure",
  states: [
    {
      elapsed_minutes: 0,
      city_state: {
        nodes: [node("hub", "SUBSTATION", "FAILED"), originalNodes[1]],
      },
    },
    {
      elapsed_minutes: 30,
      city_state: {
        nodes: [
          node("hub", "SUBSTATION", "FAILED"),
          node("east", "NEIGHBORHOOD", "DEGRADED"),
        ],
      },
    },
  ],
  events: [
    event(30, "east", "OPERATIONAL", "DEGRADED"),
    event(0, "hub", "OPERATIONAL", "FAILED"),
  ],
  final_metrics: { system_risk_score: null },
  risk_rankings: {
    "0": riskRanking,
    "30": {
      ...riskRanking,
      nodes: [riskNode("hub", 60, 80, 80), riskNode("east", 30, 50, 40)],
    },
  },
};
const response = (body: unknown, ok = true, status = 200) => ({
  ok,
  status,
  json: async () => body,
});
const deferred = () => {
  let resolve!: (value: ReturnType<typeof response>) => void;
  const promise = new Promise<ReturnType<typeof response>>((done) => {
    resolve = done;
  });
  return { promise, resolve };
};
async function mount(fetchImpl: typeof fetch) {
  globalThis.fetch = ((input: RequestInfo | URL, init?: RequestInit) =>
    String(input).endsWith("/cascade")
      ? Promise.resolve(
          response(
            String(input).includes("/east/cascade") ? leafCascade : cascade,
          ) as Response,
        )
      : fetchImpl(input, init)) as typeof fetch;
  const container = document.createElement("div");
  document.body.append(container);
  const root = createRoot(container);
  await act(async () => {
    root.render(<App />);
    await Promise.resolve();
  });
  return {
    container,
    async cleanup() {
      await act(async () => root.unmount());
      container.remove();
    },
  };
}
async function click(element: Element | null) {
  assert.ok(element, "expected clickable element");
  await act(async () => {
    (element as HTMLElement).click();
    await Promise.resolve();
  });
}
async function settle() {
  await act(async () => {
    await new Promise((done) => setTimeout(done, 0));
  });
}
function button(container: Element, name: string) {
  return (
    [...container.querySelectorAll("button")].find((item) =>
      item.textContent?.includes(name),
    ) ?? null
  );
}

test("response replay uses the shared clock, event feed, and reset controls", async () => {
  const resources = {
    mobile_generators: 0,
    fuel_gallons: 0,
    electrical_crews: 0,
    traffic_crews: 0,
    emergency_vehicles: 0,
    response_personnel: 0,
  };
  const outcomes = {
    critical_failures: 1,
    people_affected: 1200,
    hospital_downtime_minutes: 0,
    system_risk: 60,
    recovery_time_minutes: null,
    remaining_impaired_nodes: 2,
    resource_utilization: resources,
  };
  const comparison = {
    comparison_id: "replay-id",
    response_result: result,
    baseline: { pristine_state: snapshot },
    summary: { baseline: outcomes, response: outcomes, assumptions: [] },
  };
  let requested = false;
  const app = await mount(async (input, options) => {
    const url = String(input);
    if (url.endsWith("/counterfactual/comparisons")) {
      requested = true;
      assert.equal(options?.method, "POST");
      return response(comparison) as Response;
    }
    return response(url.endsWith("/risk") ? riskRanking : snapshot) as Response;
  });
  try {
    await click(button(app.container, "APPLY RESPONSE & REPLAY"));
    assert.equal(requested, true);
    assert.match(app.container.textContent ?? "", /RESPONSE SIMULATION CLOCK/);
    assert.match(app.container.textContent ?? "", /Before and after response/);
    await act(async () => {
      await new Promise((done) => setTimeout(done, 700));
    });
    assert.match(
      app.container.querySelector(".event-feed")?.textContent ??
        app.container.textContent ??
        "",
      /Grid pressure spread/,
    );
    await click(button(app.container, "Pause"));
    await click(button(app.container, "Reset"));
    assert.doesNotMatch(
      app.container.textContent ?? "",
      /Before and after response/,
    );
  } finally {
    await app.cleanup();
  }
});

test("renders API nodes on the map and shows selected details", async () => {
  const app = await mount(
    async (input) =>
      response(
        String(input).endsWith("/risk") ? riskRanking : snapshot,
      ) as Response,
  );
  try {
    assert.equal(
      app.container.querySelectorAll(".leaflet-marker-icon").length,
      2,
    );
    assert.match(app.container.textContent ?? "", /Grid hub/);
    await click(app.container.querySelector('[title*="East neighborhood"]'));
    assert.match(
      app.container.querySelector(".detail-panel")?.textContent ?? "",
      /East neighborhood/,
    );
    assert.match(
      app.container.querySelector(".metrics-grid")?.textContent ?? "",
      /PEOPLE AFFECTED0/,
    );
  } finally {
    await app.cleanup();
  }
});

test("sorts critical infrastructure and highlights a selected map asset", async () => {
  const app = await mount(
    async (input) =>
      response(
        String(input).endsWith("/risk") ? riskRanking : snapshot,
      ) as Response,
  );
  try {
    await settle();
    const panel = app.container.querySelector(".risk-panel");
    assert.ok(panel);
    const rows = () => [...panel.querySelectorAll(".risk-row")];
    assert.match(rows()[0].textContent ?? "", /East neighborhood/);
    const sort = panel.querySelector("select");
    assert.ok(sort);
    await act(async () => {
      sort.value = "impact";
      sort.dispatchEvent(new dom.window.Event("change", { bubbles: true }));
    });
    assert.match(rows()[0].textContent ?? "", /Grid hub/);
    await click(rows()[1]);
    assert.match(rows()[1].className, /risk-row-selected/);
    assert.equal(
      app.container.querySelectorAll(".asset-icon-selected").length,
      1,
    );
    assert.match(
      app.container.querySelector(".detail-panel")?.textContent ?? "",
      /Primary drivers: criticality, human exposure/,
    );
  } finally {
    await app.cleanup();
  }
});

test("explores a failed asset from map, event feed, and risk ranking", async () => {
  const app = await mount(
    async (input) =>
      response(
        String(input).endsWith("/simulate")
          ? result
          : String(input).endsWith("/risk")
            ? riskRanking
            : snapshot,
      ) as Response,
  );
  try {
    await click(button(app.container, "SIMULATE BLACKOUT"));
    await act(async () => {
      await new Promise((done) => setTimeout(done, 700));
    });
    await click(app.container.querySelector('[title*="Grid hub"]'));
    await settle();
    const explorer = app.container.querySelector(".cascade-panel");
    assert.ok(explorer);
    assert.match(explorer.textContent ?? "", /Grid hub · failed/);
    assert.match(explorer.textContent ?? "", /East neighborhood/);
    assert.match(
      explorer.textContent ?? "",
      /power · 90% weight · 15 min delay/,
    );
    assert.match(
      explorer.textContent ?? "",
      /supply · 80% weight · 10 min delay/,
    );
    assert.match(explorer.textContent ?? "", /1,200 residents/);
    assert.equal(
      explorer.querySelectorAll('.cascade-tree > li[data-depth="2"]').length,
      1,
    );

    await click(
      app.container.querySelector(
        '.risk-row[aria-label="Highlight East neighborhood on map"]',
      ),
    );
    assert.match(explorer.textContent ?? "", /No downstream assets/);
    await click(
      app.container.querySelector(
        '.risk-row[aria-label="Highlight Grid hub on map"]',
      ),
    );
    await settle();
    assert.match(explorer.textContent ?? "", /Potential downstream chain 2/);
    assert.match(
      explorer.textContent ?? "",
      /from East neighborhood · access · 70% weight · 30 min delay/,
    );

    await click(app.container.querySelector(".event-asset-button"));
    await settle();
    assert.match(explorer.textContent ?? "", /Grid hub · failed/);
    assert.equal(
      app.container.querySelectorAll(".asset-icon-selected").length,
      1,
    );
  } finally {
    await app.cleanup();
  }
});

test("dims unrelated map assets and shows the recorded cause chain", async (t) => {
  const west = {
    ...node("west", "WAREHOUSE"),
    name: "West warehouse",
    coordinates: { latitude: 37.38, longitude: -121.92 },
  };
  const city = { ...snapshot, count: 3, nodes: [...originalNodes, west] };
  const run = {
    ...result,
    states: result.states.map((state) => ({
      ...state,
      city_state: {
        nodes: [
          ...state.city_state.nodes.map((item) =>
            item.id === "east" && state.elapsed_minutes === 30
              ? { ...item, status: "CRITICAL" }
              : item,
          ),
          west,
        ],
      },
    })),
    events: [
      { ...result.events[0], new_status: "CRITICAL", source_node_id: "hub" },
      { ...result.events[1], source_node_id: null },
    ],
  };
  const app = await mount(
    async (input) =>
      response(
        String(input).endsWith("/simulate")
          ? run
          : String(input).endsWith("/risk")
            ? riskRanking
            : city,
      ) as Response,
  );
  try {
    await click(button(app.container, "SIMULATE BLACKOUT"));
    for (let step = 0; step < 4; step += 1) {
      await act(async () => {
        await new Promise((done) => setTimeout(done, 650));
      });
    }
    await click(
      app.container.querySelector(
        '.risk-row[aria-label="Highlight Grid hub on map"]',
      ),
    );
    await settle();
    assert.equal(
      app.container.querySelectorAll(".asset-icon-dimmed").length,
      1,
    );
    assert.equal(
      app.container.querySelectorAll(".cascade-map-path-potential").length,
      1,
    );
    assert.match(
      app.container.querySelector(".cascade-panel")?.textContent ?? "",
      /Currently impaired downstream: 1,200 residents/,
    );

    await click(
      app.container.querySelector(
        '.risk-row[aria-label="Highlight East neighborhood on map"]',
      ),
    );
    await settle();
    assert.equal(
      app.container.querySelectorAll(".asset-icon-dimmed").length,
      1,
    );
    assert.equal(
      app.container.querySelectorAll(".cascade-map-path-recorded").length,
      1,
    );
    const explorer = app.container.querySelector(".cascade-panel");
    assert.match(explorer?.textContent ?? "", /Recorded event chain 2/);
    assert.match(explorer?.textContent ?? "", /T\+0 · Grid hub became failed/);
    assert.match(
      explorer?.textContent ?? "",
      /T\+30 · East neighborhood became critical/,
    );
    assert.match(
      explorer?.textContent ?? "",
      /Currently impaired downstream: 0 residents/,
    );

    const leaflet = await import("leaflet");
    const fit = t.mock.method(leaflet.default.Map.prototype, "fitBounds");
    await click(button(app.container, "Clear focus"));
    assert.equal(fit.mock.callCount(), 1);
    assert.equal(
      app.container.querySelectorAll(".asset-icon-dimmed").length,
      0,
    );
    assert.equal(
      app.container.querySelectorAll(".cascade-map-path-recorded").length,
      0,
    );
  } finally {
    await app.cleanup();
  }
});

test("restores initial failure evidence from the current scenario state", async () => {
  const currentState = {
    nodes: [node("hub", "SUBSTATION", "FAILED"), originalNodes[1]],
    event_history: [
      {
        sequence: 0,
        time: "2026-07-15T14:00:00-07:00",
        node_id: "hub",
        status: "FAILED",
      },
    ],
  };
  const app = await mount(
    async (input) =>
      response(
        String(input).endsWith("/state")
          ? currentState
          : String(input).endsWith("/risk")
            ? riskRanking
            : snapshot,
      ) as Response,
  );
  try {
    await settle();
    assert.match(
      app.container.querySelector(".event-list")?.textContent ?? "",
      /T\+0.*Grid hub/s,
    );
    await click(app.container.querySelector(".event-asset-button"));
    await settle();
    assert.match(
      app.container.querySelector(".cascade-panel")?.textContent ?? "",
      /Recorded event chain 1/,
    );
    assert.match(
      app.container.querySelector(".cascade-panel")?.textContent ?? "",
      /T\+0 · Grid hub became failed/,
    );
  } finally {
    await app.cleanup();
  }
});

test("shows events in time order and updates metrics with playback", async () => {
  const app = await mount(
    async (input) =>
      response(
        String(input).endsWith("/simulate")
          ? result
          : String(input).endsWith("/risk")
            ? riskRanking
            : snapshot,
      ) as Response,
  );
  try {
    await click(button(app.container, "SIMULATE BLACKOUT"));
    for (let step = 0; step < 4; step += 1) {
      await act(async () => {
        await new Promise((done) => setTimeout(done, 650));
      });
    }
    const feed = app.container.querySelectorAll(".event-list li");
    assert.equal(feed.length, 2);
    assert.match(
      feed[0].textContent ?? "",
      /T\+0.*Grid hub.*operational → failed.*grid pressure/is,
    );
    assert.match(
      feed[1].textContent ?? "",
      /T\+30.*East neighborhood.*operational → degraded.*grid pressure/is,
    );
    const metrics =
      app.container.querySelector(".metrics-grid")?.textContent ?? "";
    assert.match(metrics, /1,200/);
    assert.match(metrics, /HIGHEST ASSET RISK60\.0 \/ 100/);
  } finally {
    await app.cleanup();
  }
});

test("reset ignores a late simulation response and prevents duplicate runs", async () => {
  const pending = deferred();
  let simulateCalls = 0;
  let resetCalls = 0;
  const app = await mount(async (input) => {
    if (String(input).endsWith("/risk"))
      return response(riskRanking) as Response;
    if (String(input).endsWith("/simulate")) {
      simulateCalls += 1;
      return pending.promise as Promise<Response>;
    }
    if (String(input).endsWith("/reset")) {
      resetCalls += 1;
      return response({ nodes: originalNodes }) as Response;
    }
    return response(snapshot) as Response;
  });
  try {
    const run = button(app.container, "SIMULATE BLACKOUT");
    assert.ok(run);
    await act(async () => {
      run.click();
      run.click();
      await Promise.resolve();
    });
    assert.equal(simulateCalls, 1);
    await click(button(app.container, "Reset"));
    pending.resolve(response(result));
    await settle();
    assert.equal(resetCalls, 1);
    assert.equal(app.container.querySelectorAll(".event-list li").length, 0);
    assert.match(
      app.container.querySelector(".clock")?.textContent ?? "",
      /T\+0/,
    );
    assert.match(
      app.container.querySelector(".metrics-grid")?.textContent ?? "",
      /FAILED INFRASTRUCTURE0/,
    );
  } finally {
    await app.cleanup();
  }
});

test("reset during playback clears queued events before a fresh run", async () => {
  const app = await mount(async (input) => {
    if (String(input).endsWith("/risk"))
      return response(riskRanking) as Response;
    if (String(input).endsWith("/simulate"))
      return response(result) as Response;
    if (String(input).endsWith("/reset"))
      return response({ nodes: originalNodes }) as Response;
    return response(snapshot) as Response;
  });
  try {
    await click(button(app.container, "SIMULATE BLACKOUT"));
    await act(async () => {
      await new Promise((done) => setTimeout(done, 650));
    });
    assert.equal(app.container.querySelectorAll(".event-list li").length, 1);
    await click(button(app.container, "Reset"));
    await act(async () => {
      await new Promise((done) => setTimeout(done, 700));
    });
    assert.equal(app.container.querySelectorAll(".event-list li").length, 0);
    assert.match(
      app.container.querySelector(".metrics-grid")?.textContent ?? "",
      /FAILED INFRASTRUCTURE0/,
    );
    await click(button(app.container, "SIMULATE BLACKOUT"));
    await act(async () => {
      await new Promise((done) => setTimeout(done, 650));
    });
    assert.equal(app.container.querySelectorAll(".event-list li").length, 1);
  } finally {
    await app.cleanup();
  }
});

test("shows API failures and permits retry with a clean state", async () => {
  let failures = 0;
  const app = await mount(async (input) => {
    if (String(input).endsWith("/risk"))
      return response(riskRanking) as Response;
    if (String(input).endsWith("/simulate")) {
      failures += 1;
      return response({}, false, 503) as Response;
    }
    return response(snapshot) as Response;
  });
  try {
    await click(button(app.container, "SIMULATE BLACKOUT"));
    assert.match(
      app.container.querySelector('[role="alert"]')?.textContent ?? "",
      /503/,
    );
    assert.equal(app.container.querySelectorAll(".event-list li").length, 0);
    await click(button(app.container, "SIMULATE BLACKOUT"));
    assert.equal(failures, 2);
  } finally {
    await app.cleanup();
  }
});

test("shows an infrastructure load error and recovers on retry", async () => {
  let loads = 0;
  const app = await mount(async (input) => {
    if (String(input).endsWith("/risk"))
      return response(riskRanking) as Response;
    if (String(input).endsWith("/state"))
      return response({ nodes: originalNodes }) as Response;
    loads += 1;
    return loads === 1
      ? (response({}, false, 503) as Response)
      : (response(snapshot) as Response);
  });
  try {
    assert.match(
      app.container.querySelector('[role="alert"]')?.textContent ?? "",
      /503/,
    );
    await click(button(app.container, "Retry"));
    assert.equal(loads, 2);
    assert.equal(
      app.container.querySelectorAll(".leaflet-marker-icon").length,
      2,
    );
  } finally {
    await app.cleanup();
  }
});

test("dashboard plans from the paused playback snapshot and drops a late plan after reset", async () => {
  const pending = deferred();
  const fullState = {
    ...snapshot,
    scenario_id: "extreme-heat-grid-failure",
    simulation_time: "2026-07-15T14:00:00-07:00",
    duration_minutes: 120,
    dependency_edges: [
      { provider_id: "hub", dependent_id: "east", weight: 0.9 },
    ],
    resource_inventory: {
      mobile_generators: 1,
      fuel_gallons: 100,
      electrical_crews: 1,
      traffic_crews: 1,
      emergency_vehicles: 2,
      response_personnel: 4,
    },
  };
  const simulated = {
    ...result,
    states: result.states.map((state) => ({
      ...state,
      city_state: { ...fullState, nodes: state.city_state.nodes },
    })),
  };
  let planned: unknown = null;
  const app = await mount(async (input, options) => {
    const url = String(input);
    if (url.endsWith("/optimization/plan")) {
      planned = JSON.parse(String(options?.body));
      return pending.promise as Promise<Response>;
    }
    return response(
      url.endsWith("/simulate")
        ? simulated
        : url.endsWith("/risk")
          ? riskRanking
          : fullState,
    ) as Response;
  });
  try {
    await click(button(app.container, "SIMULATE BLACKOUT"));
    assert.equal(
      (button(app.container, "GENERATE RESPONSE PLAN") as HTMLButtonElement)
        .disabled,
      true,
    );
    await click(button(app.container, "Pause"));
    await click(button(app.container, "GENERATE RESPONSE PLAN"));
    assert.deepEqual(
      (planned as { current_city_state: unknown }).current_city_state,
      simulated.states[0].city_state,
    );
    await click(button(app.container, "Reset"));
    await act(async () =>
      pending.resolve(
        response({
          run_id: "late",
          selected_candidates: [],
          assessment: { optimization_input: { current_city_state: fullState } },
        }),
      ),
    );
    assert.equal(app.container.querySelector(".response-plan-panel a"), null);
    assert.equal(
      (button(app.container, "GENERATE RESPONSE PLAN") as HTMLButtonElement)
        .disabled,
      false,
    );
  } finally {
    await app.cleanup();
  }
});
