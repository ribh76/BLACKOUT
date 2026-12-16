import assert from "node:assert/strict";
import test from "node:test";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { ComparisonPanel, improvement } from "../src/ComparisonPanel";
import type { Comparison } from "../src/ComparisonPanel";

test("improvement preserves harm and handles zero and unobserved recovery", () => {
  assert.equal(improvement(100, 60), "+40 (40.0%)");
  assert.equal(improvement(100, 120), "-20 (-20.0%)");
  assert.equal(improvement(0, 10), "-10 (N/A)");
  assert.equal(improvement(0, 0), "0 (0%)");
  assert.equal(improvement(null, 60), "Not observed");
});

test("summary warns on no benefit and shows observed recovery as improvement", () => {
  const metrics = {
    critical_failures: 1,
    people_affected: 100,
    hospital_downtime_minutes: 30,
    system_risk: 20,
    recovery_time_minutes: null,
    remaining_impaired_nodes: 2,
    resource_utilization: {
      mobile_generators: 0,
      fuel_gallons: 0,
      electrical_crews: 0,
      traffic_crews: 0,
      emergency_vehicles: 0,
      response_personnel: 0,
    },
  };
  const record = {
    comparison_id: "saved-comparison",
    summary: { baseline: metrics, response: { ...metrics }, assumptions: [] },
  } as unknown as Comparison;
  assert.match(
    renderToStaticMarkup(<ComparisonPanel comparison={record} />),
    /produces no improvement/,
  );
  record.summary.response.people_affected = 50;
  const markup = renderToStaticMarkup(<ComparisonPanel comparison={record} />);
  assert.doesNotMatch(markup, /produces no improvement/);
  assert.match(markup, /50 \(50.0%\)/);
});
