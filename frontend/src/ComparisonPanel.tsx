import React from "react";
import type { SimulationResult } from "./playback";
import { resourceLabels } from "./optimization";
import type { ResourceInventory } from "./optimization";

type Outcomes = {
  critical_failures: number;
  people_affected: number;
  hospital_downtime_minutes: number;
  system_risk: number;
  recovery_time_minutes: number | null;
  remaining_impaired_nodes: number;
  resource_utilization: ResourceInventory;
};
export type Comparison = {
  comparison_id: string;
  response_result: SimulationResult;
  baseline: {
    pristine_state: {
      nodes: SimulationResult["states"][number]["city_state"]["nodes"];
    };
  };
  summary: { baseline: Outcomes; response: Outcomes; assumptions: string[] };
};
const measures = [
  ["critical_failures", "Critical facility failures"],
  ["people_affected", "People affected"],
  ["hospital_downtime_minutes", "Hospital downtime (hospital-minutes)"],
  ["system_risk", "System risk (points)"],
  ["recovery_time_minutes", "Recovery time (minutes)"],
] as const;

export function improvement(before: number | null, after: number | null) {
  if (before === null || after === null) return "Not observed";
  const delta = Math.round((before - after) * 100) / 100;
  const percentage =
    before === 0
      ? after === 0
        ? "0%"
        : "N/A"
      : `${((100 * delta) / before).toFixed(1)}%`;
  return `${delta > 0 ? "+" : ""}${delta.toLocaleString()} (${percentage})`;
}

export function ComparisonPanel({ comparison }: { comparison: Comparison }) {
  const { baseline, response } = comparison.summary;
  const improved =
    measures.some(
      ([key]) =>
        baseline[key] !== null &&
        response[key] !== null &&
        response[key]! < baseline[key]!,
    ) ||
    (baseline.recovery_time_minutes === null &&
      response.recovery_time_minutes !== null) ||
    response.remaining_impaired_nodes < baseline.remaining_impaired_nodes;
  return (
    <section
      className="response-plan-panel"
      aria-label="Before and after response"
    >
      <h2>Before and after response</h2>
      <p>Full simulation outcomes · Comparison {comparison.comparison_id}</p>
      {!improved && (
        <p className="plan-notice" role="alert">
          Warning: this intervention plan produces no improvement in the
          compared outcomes.
        </p>
      )}
      <div className="plan-resources">
        <table>
          <caption>
            Outcome comparison · Positive improvement means less harm
          </caption>
          <thead>
            <tr>
              <th scope="col">Measure</th>
              <th scope="col">No intervention</th>
              <th scope="col">Response</th>
              <th scope="col">Improvement (absolute / percent)</th>
            </tr>
          </thead>
          <tbody>
            {measures.map(([key, label]) => (
              <tr key={key}>
                <th scope="row">{label}</th>
                <td>
                  {baseline[key]?.toLocaleString() ??
                    "Not recovered within horizon"}
                </td>
                <td>
                  {response[key]?.toLocaleString() ??
                    "Not recovered within horizon"}
                </td>
                <td>{improvement(baseline[key], response[key])}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="plan-resources">
        <table>
          <caption>Resources reserved</caption>
          <thead>
            <tr>
              <th scope="col">Resource</th>
              <th scope="col">No intervention</th>
              <th scope="col">Response</th>
            </tr>
          </thead>
          <tbody>
            {(Object.keys(resourceLabels) as (keyof ResourceInventory)[]).map(
              (key) => (
                <tr key={key}>
                  <th scope="row">{resourceLabels[key]}</th>
                  <td>{baseline.resource_utilization[key]}</td>
                  <td>{response.resource_utilization[key]}</td>
                </tr>
              ),
            )}
          </tbody>
        </table>
      </div>
      <p>
        Percent change is unavailable when the baseline is zero. Recovery change
        is unavailable unless both runs recover.
      </p>
      <details>
        <summary>Metric assumptions</summary>
        <ul>
          {comparison.summary.assumptions.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      </details>
    </section>
  );
}
