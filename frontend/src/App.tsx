import React, { useCallback, useEffect, useRef, useState } from "react";
import L from "leaflet";
import { AnalystPanel } from "./AnalystPanel";
import { ResponsePlanPanel } from "./ResponsePlanPanel";
import { ComparisonPanel } from "./ComparisonPanel";
import type { Comparison } from "./ComparisonPanel";
import { isPlanningState } from "./optimization";
import type { PlanningCityState } from "./optimization";
import { CascadeExplorer } from "./CascadeExplorer";
import type { CascadeResponse } from "./cascade";
import {
  applyPlaybackStep,
  buildPlaybackSteps,
  currentMetrics,
  traceCausalSequence,
  recordedSources,
} from "./playback";
import type {
  InfrastructureNode,
  InfrastructureSnapshot,
  InfrastructureType,
  NodeStatus,
  NodeRisk,
  PlaybackStep,
  RiskRanking,
  SimulationEvent,
  SimulationResult,
} from "./playback";

const apiUrl = import.meta.env?.VITE_API_URL ?? "http://localhost:8000";
const mapboxToken = import.meta.env?.VITE_MAPBOX_ACCESS_TOKEN;
const SAN_JOSE: L.LatLngExpression = [37.3355, -121.89];
const SAN_JOSE_BOUNDS = L.latLngBounds([37.225, -121.965], [37.422, -121.805]);
const statusColors = {
  OPERATIONAL: "#42c6b2",
  DEGRADED: "#f3cb54",
  CRITICAL: "#f28b48",
  FAILED: "#e85a62",
} as const;
type PlaybackPhase =
  "idle" | "loading" | "running" | "paused" | "complete" | "resetting";
const SCENARIO_ID = "extreme-heat-grid-failure";
const STEP_DELAY_MS = 600;
const typeLabels: Record<InfrastructureType, string> = {
  SUBSTATION: "Substation",
  HOSPITAL: "Hospital",
  INTERSECTION: "Intersection",
  PHARMACY: "Pharmacy",
  SHELTER: "Shelter",
  COOLING_CENTER: "Cooling center",
  WAREHOUSE: "Warehouse",
  NEIGHBORHOOD: "Neighborhood",
  EMERGENCY_ROUTE: "Emergency route",
};
// Each asset type has a distinct pictogram, independent of its status color.
const typeSymbols: Record<InfrastructureType, string> = {
  SUBSTATION: '<path d="M14 2 6 13h6l-2 9 8-12h-6l2-8Z"/>',
  HOSPITAL: '<path d="M10 3h4v7h7v4h-7v7h-4v-7H3v-4h7V3Z"/>',
  INTERSECTION:
    '<path d="M10 2h4v8h8v4h-8v8h-4v-8H2v-4h8V2Z"/><circle cx="12" cy="12" r="2" fill="currentColor"/>',
  PHARMACY:
    '<path d="M7 4a4 4 0 0 1 5 0l8 8a4 4 0 0 1-6 6L6 10a4 4 0 0 1 1-6Z"/><path d="m9 13 4-4" fill="none" stroke="currentColor" stroke-width="2"/>',
  SHELTER:
    '<path d="m2 11 10-8 10 8v10H2V11Z"/><path d="M10 21v-7h4v7" fill="none" stroke="currentColor" stroke-width="2"/>',
  COOLING_CENTER:
    '<path d="M12 2v20M2 12h20M5 5l14 14M19 5 5 19" fill="none" stroke="currentColor" stroke-width="2"/>',
  WAREHOUSE:
    '<path d="m2 9 10-6 10 6v12H2V9Z"/><path d="M7 21v-9h10v9M7 16h10" fill="none" stroke="currentColor" stroke-width="2"/>',
  NEIGHBORHOOD:
    '<path d="M2 10h6v11H2V10Zm7-7h7v18H9V3Zm8 9h5v9h-5v-9Z"/><path d="M4 13h2M11 7h3M11 11h3M19 15h1" fill="none" stroke="currentColor" stroke-width="1.5"/>',
  EMERGENCY_ROUTE:
    '<path d="M3 19h7v-5h5v-4h6" fill="none" stroke="currentColor" stroke-width="3"/><path d="m16 5 5 5-5 5" fill="none" stroke="currentColor" stroke-width="3"/>',
};
function symbol(type: InfrastructureType) {
  return `<svg viewBox="0 0 24 24" aria-hidden="true" fill="currentColor">${typeSymbols[type]}</svg>`;
}
type MapFocus = {
  nodeIds: Set<string>;
  paths: { from: string; to: string; recorded: boolean }[];
};
function markerIcon(
  node: InfrastructureNode,
  selected: boolean,
  affected: boolean,
  dimmed: boolean,
) {
  return L.divIcon({
    className: "asset-icon-wrap",
    html: `<span class="asset-icon${selected ? " asset-icon-selected" : ""}${affected ? " asset-icon-affected" : ""}${dimmed ? " asset-icon-dimmed" : ""}" style="--asset-color:${statusColors[node.status]}">${symbol(node.type)}</span>`,
    iconSize: [32, 32],
    iconAnchor: [16, 16],
    popupAnchor: [0, -15],
  });
}
function CityMap({
  nodes,
  selectedId,
  onSelect,
  focus,
}: {
  nodes: InfrastructureNode[];
  selectedId: string | null;
  onSelect: (id: string) => void;
  focus: MapFocus | null;
}) {
  const containerRef = useRef<HTMLDivElement>(null);
  const mapRef = useRef<L.Map | null>(null);
  const layerRef = useRef<L.LayerGroup | null>(null);
  useEffect(() => {
    if (!containerRef.current) return;
    const map = L.map(containerRef.current, {
      center: SAN_JOSE,
      zoom: 12,
      minZoom: 10,
      maxZoom: 17,
      zoomControl: false,
    });
    mapRef.current = map;
    L.control.zoom({ position: "bottomright" }).addTo(map);
    if (mapboxToken) {
      L.tileLayer(
        `https://api.mapbox.com/styles/v1/mapbox/dark-v11/tiles/{z}/{x}/{y}?access_token=${encodeURIComponent(mapboxToken)}`,
        {
          tileSize: 512,
          zoomOffset: -1,
          maxZoom: 17,
          attribution:
            '&copy; <a href="https://www.mapbox.com/about/maps/">Mapbox</a> &copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
        },
      ).addTo(map);
    } else {
      L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
        maxZoom: 17,
        attribution:
          '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
      }).addTo(map);
    }
    layerRef.current = L.layerGroup().addTo(map);
    const frame = requestAnimationFrame(() => {
      map.invalidateSize();
      map.fitBounds(SAN_JOSE_BOUNDS, {
        padding: [24, 24],
        maxZoom: 12,
        animate: false,
      });
    });
    return () => {
      cancelAnimationFrame(frame);
      map.remove();
      mapRef.current = null;
      layerRef.current = null;
    };
  }, []);
  useEffect(() => {
    if (selectedId === null) {
      mapRef.current?.fitBounds(SAN_JOSE_BOUNDS, {
        padding: [24, 24],
        maxZoom: 12,
        animate: false,
      });
    }
  }, [selectedId]);
  useEffect(() => {
    const layer = layerRef.current;
    if (!layer) return;
    layer.clearLayers();
    const byId = new Map(nodes.map((node) => [node.id, node]));
    for (const path of focus?.paths ?? []) {
      const from = byId.get(path.from);
      const to = byId.get(path.to);
      if (!from || !to) continue;
      L.polyline(
        [
          [from.coordinates.latitude, from.coordinates.longitude],
          [to.coordinates.latitude, to.coordinates.longitude],
        ],
        {
          color: path.recorded ? "#ffba79" : "#68bdb1",
          weight: path.recorded ? 4 : 2,
          opacity: path.recorded ? 0.95 : 0.68,
          dashArray: path.recorded ? undefined : "5 6",
          interactive: false,
          className: path.recorded
            ? "cascade-map-path-recorded"
            : "cascade-map-path-potential",
        },
      ).addTo(layer);
    }
    nodes.forEach((node) => {
      const marker = L.marker(
        [node.coordinates.latitude, node.coordinates.longitude],
        {
          icon: markerIcon(
            node,
            selectedId === node.id,
            Boolean(focus?.nodeIds.has(node.id)),
            Boolean(focus && !focus.nodeIds.has(node.id)),
          ),
          title: `${node.name} — ${typeLabels[node.type]}, ${node.status.toLowerCase()}`,
        },
      );
      marker.on("click", () => onSelect(node.id));
      marker.addTo(layer);
    });
  }, [nodes, selectedId, onSelect, focus]);
  return (
    <div
      ref={containerRef}
      className="city-map"
      aria-label="Map of San Jose infrastructure"
    />
  );
}
export function App() {
  const replayPlanId = useRef<string | null>(null);
  const [comparison, setComparison] = useState<Comparison | null>(null);
  const [runMode, setRunMode] = useState("Baseline");
  const [snapshot, setSnapshot] = useState<InfrastructureSnapshot | null>(null);
  const [planningState, setPlanningState] = useState<PlanningCityState | null>(
    null,
  );
  const [planningStates, setPlanningStates] = useState<
    Record<string, PlanningCityState>
  >({});
  const [nodes, setNodes] = useState<InfrastructureNode[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [cascade, setCascade] = useState<CascadeResponse | null>(null);
  const [explorerActive, setExplorerActive] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [simulationError, setSimulationError] = useState<string | null>(null);
  const [retryKey, setRetryKey] = useState(0);
  const [phase, setPhase] = useState<PlaybackPhase>("idle");
  const [elapsedMinutes, setElapsedMinutes] = useState(0);
  const [feed, setFeed] = useState<SimulationEvent[]>([]);
  const [steps, setSteps] = useState<PlaybackStep[]>([]);
  const [stepIndex, setStepIndex] = useState(0);
  const [riskRanking, setRiskRanking] = useState<RiskRanking | null>(null);
  const [riskRankings, setRiskRankings] = useState<Record<
    string,
    RiskRanking
  > | null>(null);
  const [riskError, setRiskError] = useState<string | null>(null);
  const [riskRefreshKey, setRiskRefreshKey] = useState(0);
  const [riskSort, setRiskSort] = useState<"risk" | "impact" | "priority">(
    "risk",
  );
  const riskRequestRef = useRef<AbortController | null>(null);
  const generationRef = useRef(0);
  const requestRef = useRef<{
    kind: "simulate" | "reset";
    controller: AbortController;
  } | null>(null);
  const timerRef = useRef<number | null>(null);
  const feedListRef = useRef<HTMLOListElement>(null);

  useEffect(
    () => () => {
      generationRef.current += 1;
      requestRef.current?.controller.abort();
      riskRequestRef.current?.abort();
      if (timerRef.current !== null) window.clearTimeout(timerRef.current);
    },
    [],
  );

  useEffect(() => {
    const controller = new AbortController();
    fetch(`${apiUrl}/api/infrastructure`, { signal: controller.signal })
      .then(async (response) => {
        if (!response.ok) throw new Error(`API returned ${response.status}`);
        const data = (await response.json()) as InfrastructureSnapshot;
        const stateResponse = await fetch(
          `${apiUrl}/api/scenarios/${SCENARIO_ID}/state`,
          { signal: controller.signal },
        );
        if (!stateResponse.ok)
          throw new Error(
            `Scenario state API returned ${stateResponse.status}`,
          );
        const state = (await stateResponse.json()) as {
          nodes: InfrastructureNode[];
          event_history?: {
            sequence: number;
            time: string;
            node_id: string;
            status: NodeStatus;
          }[];
        };
        if (!Array.isArray(state.nodes))
          throw new Error("Invalid scenario state response");
        return { data, state };
      })
      .then(({ data, state }) => {
        if (!Array.isArray(data.nodes))
          throw new Error("Invalid infrastructure response");
        setSnapshot(data);
        setNodes(state.nodes);
        setPlanningState(isPlanningState(state) ? state : null);
        setFeed(
          (state.event_history ?? []).map((event): SimulationEvent => {
            const name =
              state.nodes.find((node) => node.id === event.node_id)?.name ??
              event.node_id;
            return {
              elapsed_minutes: 0,
              time: event.time,
              kind: "STATUS_TRANSITION",
              node_id: event.node_id,
              old_status: "OPERATIONAL",
              new_status: event.status,
              cause: "INITIAL_SCENARIO_EVENT",
              source_node_id: null,
              explanation: `The scenario begins with ${name} ${event.status.toLowerCase()}.`,
            };
          }),
        );
        setSelectedId((current) => current ?? state.nodes[0]?.id ?? null);
        setLoadError(null);
      })
      .catch((cause: unknown) => {
        if (controller.signal.aborted) return;
        setLoadError(
          cause instanceof Error ? cause.message : "Unable to load city data",
        );
      });
    return () => controller.abort();
  }, [retryKey]);

  useEffect(() => {
    if (!snapshot) return;
    const controller = new AbortController();
    riskRequestRef.current = controller;
    fetch(`${apiUrl}/api/scenarios/${SCENARIO_ID}/risk`, {
      signal: controller.signal,
    })
      .then((response) => {
        if (!response.ok)
          throw new Error(`Risk API returned ${response.status}`);
        return response.json() as Promise<RiskRanking>;
      })
      .then((data) => {
        if (!Array.isArray(data.nodes) || data.scenario_id !== SCENARIO_ID)
          throw new Error("Invalid risk response");
        if (controller.signal.aborted) return;
        setRiskRanking(data);
        setRiskError(null);
      })
      .catch((cause: unknown) => {
        if (controller.signal.aborted) return;
        setRiskError(
          cause instanceof Error ? cause.message : "Unable to load risk",
        );
      });
    return () => controller.abort();
  }, [snapshot, riskRefreshKey]);

  const runSimulation = async (responseReplay = false) => {
    if (
      !snapshot ||
      requestRef.current ||
      phase === "loading" ||
      phase === "running" ||
      phase === "paused" ||
      phase === "resetting"
    )
      return;
    const generation = ++generationRef.current;
    riskRequestRef.current?.abort();
    const controller = new AbortController();
    requestRef.current = { kind: "simulate", controller };
    setSimulationError(null);
    setComparison(null);
    setRunMode(responseReplay ? "Response" : "Baseline");
    setPhase("loading");
    setPlanningState(null);
    setPlanningStates({});
    setNodes(snapshot.nodes);
    setElapsedMinutes(0);
    setFeed([]);
    setSteps([]);
    setStepIndex(0);
    setRiskRanking(null);
    setRiskRankings(null);
    setExplorerActive(false);
    setSelectedId(null);
    try {
      const response = await fetch(
        `${apiUrl}/api/scenarios/${SCENARIO_ID}/${responseReplay ? "counterfactual/comparisons" : "simulate"}`,
        {
          method: "POST",
          signal: controller.signal,
          ...(responseReplay
            ? {
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(
                  replayPlanId.current
                    ? { optimization_run_id: replayPlanId.current }
                    : {},
                ),
              }
            : {}),
        },
      );
      if (!response.ok)
        throw new Error(`Simulation API returned ${response.status}`);
      const payload = await response.json();
      const result = (
        responseReplay ? payload.response_result : payload
      ) as SimulationResult;
      if (
        !Array.isArray(result.events) ||
        !Array.isArray(result.states) ||
        result.states.length === 0 ||
        result.states.some(
          (state) => !Array.isArray(state.city_state?.nodes),
        ) ||
        result.scenario_id !== SCENARIO_ID
      ) {
        throw new Error("Invalid simulation response");
      }
      if (generation !== generationRef.current) return;
      if (responseReplay) {
        if (!payload.summary || !payload.comparison_id)
          throw new Error("Invalid comparison response");
        setComparison(payload as Comparison);
        setNodes(payload.baseline.pristine_state.nodes);
      }
      const playback = buildPlaybackSteps(result);
      if (!result.risk_rankings?.["0"]?.nodes)
        throw new Error("Simulation response is missing risk rankings");
      setPlanningStates(
        Object.fromEntries(
          result.states
            .filter((state) => isPlanningState(state.city_state))
            .map((state) => [
              String(state.elapsed_minutes),
              state.city_state as PlanningCityState,
            ]),
        ),
      );
      setPlanningState(
        isPlanningState(result.states[0].city_state)
          ? result.states[0].city_state
          : null,
      );
      setRiskRankings(result.risk_rankings);
      setRiskRanking(result.risk_rankings["0"]);
      setRiskError(null);
      setSteps(playback);
      setPhase(playback.length ? "running" : "complete");
    } catch (cause: unknown) {
      if (generation !== generationRef.current || controller.signal.aborted)
        return;
      setSimulationError(
        cause instanceof Error ? cause.message : "Unable to run simulation",
      );
      setPhase("idle");
    } finally {
      if (requestRef.current?.controller === controller)
        requestRef.current = null;
    }
  };

  const resetSimulation = async () => {
    if (
      !snapshot ||
      phase === "resetting" ||
      requestRef.current?.kind === "reset"
    )
      return;
    const generation = ++generationRef.current;
    riskRequestRef.current?.abort();
    requestRef.current?.controller.abort();
    if (timerRef.current !== null) window.clearTimeout(timerRef.current);
    const controller = new AbortController();
    requestRef.current = { kind: "reset", controller };
    setPhase("resetting");
    setComparison(null);
    replayPlanId.current = null;
    setPlanningState(null);
    setPlanningStates({});
    setSimulationError(null);
    setNodes(snapshot.nodes);
    setElapsedMinutes(0);
    setFeed([]);
    setSteps([]);
    setStepIndex(0);
    setRiskRanking(null);
    setRiskRankings(null);
    setExplorerActive(false);
    setSelectedId(null);
    try {
      const response = await fetch(
        `${apiUrl}/api/scenarios/${SCENARIO_ID}/reset`,
        { method: "POST", signal: controller.signal },
      );
      if (!response.ok)
        throw new Error(`Reset API returned ${response.status}`);
      const result = (await response.json()) as { nodes: InfrastructureNode[] };
      if (!Array.isArray(result.nodes))
        throw new Error("Invalid reset response");
      if (generation !== generationRef.current) return;
      setNodes(result.nodes);
      setPlanningState(isPlanningState(result) ? result : null);
      setRiskRefreshKey((key) => key + 1);
      setPhase("idle");
    } catch (cause: unknown) {
      if (generation !== generationRef.current || controller.signal.aborted)
        return;
      setSimulationError(
        cause instanceof Error ? cause.message : "Unable to reset simulation",
      );
      setPhase("idle");
    } finally {
      if (requestRef.current?.controller === controller)
        requestRef.current = null;
    }
  };

  useEffect(() => {
    if (phase !== "running") return;
    if (stepIndex >= steps.length) {
      setPhase("complete");
      return;
    }
    const generation = generationRef.current;
    const timer = window.setTimeout(() => {
      timerRef.current = null;
      if (generation !== generationRef.current) return;
      const step = steps[stepIndex];
      if (step.kind === "event") {
        setFeed((current) => [...current, step.event]);
      }
      setNodes((current) => applyPlaybackStep(current, step));
      if (step.kind === "tick")
        setRiskRanking(riskRankings?.[String(step.elapsed_minutes)] ?? null);
      setPlanningState(planningStates[String(step.elapsed_minutes)] ?? null);
      setElapsedMinutes(step.elapsed_minutes);
      setStepIndex((current) => current + 1);
    }, STEP_DELAY_MS);
    timerRef.current = timer;
    return () => {
      window.clearTimeout(timer);
      if (timerRef.current === timer) timerRef.current = null;
    };
  }, [phase, stepIndex, steps, riskRankings, planningStates]);

  useEffect(() => {
    if (phase === "running" && feedListRef.current) {
      feedListRef.current.scrollTop = feedListRef.current.scrollHeight;
    }
  }, [feed.length, phase]);

  const selectNode = useCallback((id: string) => {
    setSelectedId(id);
    setExplorerActive(true);
  }, []);
  const clearExplorer = useCallback(() => {
    setSelectedId(null);
    setExplorerActive(false);
  }, []);
  const pausePlayback = () => {
    if (timerRef.current !== null) window.clearTimeout(timerRef.current);
    timerRef.current = null;
    setPhase("paused");
  };
  const selectedNode = nodes.find((node) => node.id === selectedId) ?? null;
  const causalEvents = traceCausalSequence(feed, selectedId);
  const focus: MapFocus | null =
    explorerActive && selectedId !== null && cascade?.node_id === selectedId
      ? {
          nodeIds: new Set([
            selectedId,
            ...cascade.downstream_tree.map((item) => item.node_id),
            ...causalEvents.map((event) => event.node_id),
          ]),
          paths: [
            ...cascade.downstream_tree.map((item) => ({
              from: item.parent_id,
              to: item.node_id,
              recorded: false,
            })),
            ...causalEvents.flatMap((event) =>
              recordedSources(event)
                .filter((source) =>
                  causalEvents.some(
                    (prior) =>
                      prior.node_id === source &&
                      prior.elapsed_minutes < event.elapsed_minutes,
                  ),
                )
                .map((source) => ({
                  from: source,
                  to: event.node_id,
                  recorded: true,
                })),
            ),
          ],
        }
      : null;
  const selectedRisk = riskRanking?.nodes.find(
    (node) => node.node_id === selectedId,
  );
  const sortedRisk = [...(riskRanking?.nodes ?? [])].sort((a, b) => {
    const value = (item: NodeRisk) =>
      riskSort === "impact"
        ? item.impact_score
        : riskSort === "priority"
          ? item.operational_priority
          : item.risk_score;
    return value(b) - value(a) || a.node_id.localeCompare(b.node_id);
  });
  const metrics = currentMetrics(nodes);
  const statuses = Object.keys(statusColors) as NodeStatus[];
  const types = Object.keys(typeLabels) as InfrastructureType[];
  const unit = selectedNode
    ? snapshot?.capacity_units[selectedNode.type]
    : undefined;
  const canRun =
    Boolean(snapshot) && (phase === "idle" || phase === "complete");
  const canReset = Boolean(snapshot) && phase !== "resetting";

  return (
    <main className="dashboard">
      <header className="topbar">
        <div className="brand">
          <span className="brand-mark" />
          BLACKOUT<span className="brand-separator">/</span>
          <span className="brand-context">CITY VIEW</span>
        </div>
        <div className="location">
          <span className="location-dot" /> SAN JOSE, CALIFORNIA{" "}
          <span className="location-divider">•</span> SIMULATED NETWORK
        </div>
      </header>
      <section className="heading" aria-labelledby="page-title">
        <div>
          <p className="eyebrow">INFRASTRUCTURE MONITOR / 01</p>
          <h1 id="page-title">
            Watch the city change<span>.</span>
          </h1>
          <p className="intro">
            Run the deterministic blackout scenario and follow each change as it
            reaches the network.
          </p>
        </div>
        <div className="network-count">
          <span>NETWORK ASSETS</span>
          <strong>{snapshot?.count ?? "—"}</strong>
          <small>across 9 infrastructure types</small>
        </div>
      </section>
      <section className="simulation-controls" aria-label="Simulation controls">
        <div className="clock">
          <span>{runMode.toUpperCase()} SIMULATION CLOCK</span>
          <strong>
            T+{elapsedMinutes}
            <small> MIN</small>
          </strong>
          <em>
            {phase === "loading"
              ? "Preparing cascade"
              : phase === "running"
                ? "Playing cascade"
                : phase === "paused"
                  ? "Paused"
                  : phase === "complete"
                    ? "Simulation complete"
                    : phase === "resetting"
                      ? "Resetting city"
                      : "Ready to simulate"}
          </em>
        </div>
        <div className="control-buttons">
          <button
            className="simulate-button"
            onClick={() => runSimulation()}
            disabled={!canRun}
          >
            {phase === "loading" ? "SIMULATING…" : "SIMULATE BLACKOUT"}
          </button>
          <button
            className="simulate-button"
            onClick={() => runSimulation(true)}
            disabled={!canRun}
          >
            APPLY RESPONSE &amp; REPLAY
          </button>
          {phase === "running" && (
            <button className="secondary-button" onClick={pausePlayback}>
              Pause
            </button>
          )}
          {phase === "paused" && (
            <button
              className="secondary-button"
              onClick={() => setPhase("running")}
            >
              Resume
            </button>
          )}
          <button
            className="secondary-button"
            onClick={resetSimulation}
            disabled={!canReset}
          >
            Reset
          </button>
        </div>
      </section>
      {simulationError && (
        <div className="error-banner" role="alert">
          {simulationError}
        </div>
      )}
      <section className="metrics-grid" aria-label="Current system metrics">
        <div className="metric-card">
          <span>PEOPLE AFFECTED</span>
          <strong>{metrics.affectedPopulation.toLocaleString()}</strong>
          <small>residents in impaired neighborhoods</small>
        </div>
        <div className="metric-card">
          <span>CRITICAL FACILITIES</span>
          <strong>{metrics.criticalFacilities}</strong>
          <small>critical or failed facilities</small>
        </div>
        <div className="metric-card">
          <span>FAILED INFRASTRUCTURE</span>
          <strong>{metrics.failedInfrastructure}</strong>
          <small>assets offline</small>
        </div>
        <div className="metric-card">
          <span>HIGHEST ASSET RISK</span>
          <strong>
            {riskRanking?.nodes.length
              ? `${Math.max(...riskRanking.nodes.map((node) => node.risk_score)).toFixed(1)} / 100`
              : "Not scored"}
          </strong>
          <small>highest backend simulated asset score</small>
        </div>
      </section>
      <AnalystPanel apiUrl={apiUrl} scenarioId={SCENARIO_ID} />
      {comparison && <ComparisonPanel comparison={comparison} />}
      <ResponsePlanPanel
        cityState={planningState}
        elapsedMinutes={elapsedMinutes}
        disabled={
          phase === "running" || phase === "loading" || phase === "resetting"
        }
        apiUrl={apiUrl}
        onSelect={selectNode}
        onPlan={(plan) => {
          replayPlanId.current =
            elapsedMinutes === 0 &&
            feed.some((event) => event.cause === "INITIAL_SCENARIO_EVENT")
              ? plan.run_id
              : null;
        }}
      />
      <section className="risk-panel" aria-label="Critical Infrastructure">
        <div className="risk-heading">
          <div>
            <p className="eyebrow">RISK AND CRITICALITY</p>
            <h2>Critical Infrastructure</h2>
            <p>Simulated likelihood × city impact, scored by the backend.</p>
          </div>
          <label>
            Sort by
            <select
              aria-label="Sort critical infrastructure"
              value={riskSort}
              onChange={(event) =>
                setRiskSort(event.target.value as typeof riskSort)
              }
            >
              <option value="risk">Risk score</option>
              <option value="impact">City impact</option>
              <option value="priority">Operational priority</option>
            </select>
          </label>
        </div>
        {riskError && (
          <p className="risk-error" role="alert">
            {riskError}
          </p>
        )}
        {!riskRanking ? (
          <p className="risk-empty">
            {riskError ? "Ranking unavailable." : "Loading risk ranking…"}
          </p>
        ) : (
          <div className="risk-list" role="list">
            {sortedRisk.map((item) => (
              <button
                key={item.node_id}
                type="button"
                role="listitem"
                className={`risk-row${selectedId === item.node_id ? " risk-row-selected" : ""}`}
                onClick={() => selectNode(item.node_id)}
                aria-label={`Highlight ${item.name} on map`}
              >
                <span className="risk-name">
                  <strong>{item.name}</strong>
                  <small>
                    {typeLabels[item.type]} · {item.status.toLowerCase()}
                  </small>
                </span>
                <span>
                  <small>RISK</small>
                  <strong>{item.risk_score.toFixed(1)}</strong>
                </span>
                <span>
                  <small>IMPACT</small>
                  <strong>{item.impact_score.toFixed(1)}</strong>
                </span>
                <span>
                  <small>PRIORITY</small>
                  <strong>{item.operational_priority.toFixed(1)}</strong>
                </span>
                <span>
                  <small>DOWNSTREAM</small>
                  <strong>{item.downstream_dependents}</strong>
                </span>
                <span
                  className="risk-quality"
                  title={item.quality_indicators.join(", ")}
                >
                  Synthetic · uncalibrated
                </span>
              </button>
            ))}
          </div>
        )}
      </section>
      <section
        className="workspace"
        aria-label="Infrastructure map and details"
      >
        <div className="map-panel">
          <div className="map-topline">
            <span>01 / GEOGRAPHIC OVERVIEW</span>
            <span>37.3355° N &nbsp; 121.8900° W</span>
          </div>
          <CityMap
            nodes={nodes}
            selectedId={selectedId}
            onSelect={selectNode}
            focus={focus}
          />
          {!snapshot && (
            <div className="map-message" role={loadError ? "alert" : "status"}>
              {loadError ? (
                <>
                  City data unavailable: {loadError}
                  <button onClick={() => setRetryKey((key) => key + 1)}>
                    Retry
                  </button>
                </>
              ) : (
                "Loading infrastructure…"
              )}
            </div>
          )}
          <div className="map-bottomline">
            <span>
              {focus
                ? "SOLID: RECORDED CAUSE · DASHED: POTENTIAL DEPENDENCY"
                : "SELECT A SYMBOL TO INSPECT AN ASSET"}
            </span>
            <span>SIMULATED LOCATIONS</span>
          </div>
        </div>
        <aside className="side-panel" aria-label="Asset details and map legend">
          <section className="detail-panel" aria-label="Node details">
            <p className="eyebrow">SELECTED ASSET</p>
            {selectedNode ? (
              <>
                <h2>{selectedNode.name}</h2>
                <div className="detail-status">
                  <span
                    className="status-swatch"
                    style={{
                      backgroundColor: statusColors[selectedNode.status],
                    }}
                  />
                  {selectedNode.status.toLowerCase()}
                </div>
                <dl className="detail-list">
                  <div>
                    <dt>Type</dt>
                    <dd>{typeLabels[selectedNode.type]}</dd>
                  </div>
                  <div>
                    <dt>Criticality</dt>
                    <dd>{Math.round(selectedNode.criticality * 100)}%</dd>
                  </div>
                  <div>
                    <dt>Population served</dt>
                    <dd>{selectedNode.population_served.toLocaleString()}</dd>
                  </div>
                  <div>
                    <dt>Backup remaining</dt>
                    <dd>
                      {selectedNode.backup_remaining.toLocaleString()} {unit}
                    </dd>
                  </div>
                  <div>
                    <dt>Current load</dt>
                    <dd>
                      {selectedNode.current_load.toLocaleString()} {unit}
                    </dd>
                  </div>
                </dl>
                {selectedRisk && (
                  <div className="risk-explanation">
                    <h3>Risk explanation</h3>
                    <p>
                      Risk {selectedRisk.risk_score.toFixed(1)} / 100 · Impact{" "}
                      {selectedRisk.impact_score.toFixed(1)} / 100 · Simulated
                      failure likelihood{" "}
                      {Math.round(selectedRisk.failure_probability * 100)}%
                    </p>
                    <p>
                      Primary drivers: {selectedRisk.primary_drivers.join(", ")}
                      .
                    </p>
                    <p>
                      {selectedRisk.downstream_dependents} downstream assets
                      {selectedRisk.downstream_node_ids.length > 0 &&
                        `: ${selectedRisk.downstream_node_ids.join(", ")}`}
                    </p>
                    <p>
                      Time to critical or failed:{" "}
                      {selectedRisk.time_to_failure_minutes === null
                        ? "not observed within 120 minutes"
                        : `${selectedRisk.time_to_failure_minutes} minutes`}
                    </p>
                    <small>
                      Quality: synthetic city data; simulated likelihood is not
                      empirically calibrated.
                    </small>
                  </div>
                )}
              </>
            ) : (
              <p className="legend-help">
                Select a symbol on the map to inspect an asset.
              </p>
            )}
          </section>
          <CascadeExplorer
            selectedNode={selectedNode}
            nodes={nodes}
            onSelect={selectNode}
            apiUrl={apiUrl}
            onCascadeChange={setCascade}
            causalEvents={causalEvents}
            onClear={clearExplorer}
            events={feed}
          />
          <section className="legend-panel" aria-label="Map legend">
            <p className="eyebrow">READING THE MAP</p>
            <h2>System status</h2>
            <ul className="status-list">
              {statuses.map((status) => (
                <li key={status}>
                  <span
                    className="status-swatch"
                    style={{ backgroundColor: statusColors[status] }}
                  />
                  <span>{status.toLowerCase()}</span>
                  <strong>
                    {nodes.filter((node) => node.status === status).length}
                  </strong>
                </li>
              ))}
            </ul>
            <div className="type-section">
              <h2>Infrastructure type</h2>
              <ul className="type-list">
                {types.map((type) => (
                  <li key={type}>
                    <span
                      className="type-symbol"
                      dangerouslySetInnerHTML={{ __html: symbol(type) }}
                    />
                    {typeLabels[type]}
                  </li>
                ))}
              </ul>
            </div>
            <p className="data-note">
              {snapshot?.data_notice ??
                "Synthetic planning data; locations are illustrative."}
            </p>
          </section>
        </aside>
      </section>
      <section className="event-panel" aria-label="Simulation event feed">
        <div className="event-heading">
          <div>
            <p className="eyebrow">CASCADE TIMELINE</p>
            <h2>
              Event feed <span>{feed.length}</span>
            </h2>
          </div>
          <p>Events appear in simulation order.</p>
        </div>
        {feed.length === 0 ? (
          <p className="empty-feed">
            Run the simulation to watch infrastructure changes appear here.
          </p>
        ) : (
          <ol ref={feedListRef} className="event-list">
            {feed.map((event, index) => {
              const node =
                nodes.find((item) => item.id === event.node_id) ??
                snapshot?.nodes.find((item) => item.id === event.node_id);
              const transition =
                event.kind === "STATUS_TRANSITION"
                  ? `${event.old_status.toLowerCase()} → ${event.new_status.toLowerCase()}`
                  : event.kind.replaceAll("_", " ").toLowerCase();
              return (
                <li
                  key={`${event.elapsed_minutes}-${event.node_id}-${event.kind}-${index}`}
                >
                  <time dateTime={event.time}>
                    T+{event.elapsed_minutes}
                    <small>{event.time.slice(11, 16)}</small>
                  </time>
                  <div>
                    {event.kind === "STATUS_TRANSITION" &&
                    (event.new_status === "CRITICAL" ||
                      event.new_status === "FAILED") ? (
                      <button
                        type="button"
                        className="event-asset-button"
                        onClick={() => selectNode(event.node_id)}
                        aria-label={`Explore cascade for ${node?.name ?? event.node_id}`}
                      >
                        {node?.name ?? event.node_id}
                      </button>
                    ) : (
                      <strong>{node?.name ?? event.node_id}</strong>
                    )}
                    <span>{transition}</span>
                    <p>
                      <b>{event.cause.replaceAll("_", " ").toLowerCase()}:</b>{" "}
                      {event.explanation}
                    </p>
                  </div>
                </li>
              );
            })}
          </ol>
        )}
      </section>
    </main>
  );
}
