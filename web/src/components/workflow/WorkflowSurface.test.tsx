import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import type { ComponentProps } from "react";

import type {
  IdeNodePortInput,
  IdeNodePortOutput,
  IdeWorkflowCapability,
  IdeWorkflowGraph,
} from "../../api/ideVerification";
import { WorkflowSurface, type WorkflowSurfaceSelection } from "./WorkflowSurface";

const out = (name: string, artifact: string): IdeNodePortOutput => ({ port: name, artifact_type: artifact });
const port = (name: string, artifact: string, required = false): IdeNodePortInput => ({
  port: name, artifact_type: artifact, required,
});

const capabilities: IdeWorkflowCapability[] = [
  {
    kind: "analysis", display: "RTL analysis", inputs: [], outputs: [out("rtl", "rtl_bundle")],
    execution_stage: "analysis", verdict_source: false, requires_approval: false,
    requires_simulation_evidence: false, consumes_revision: true, readiness: "ready", config_schema: {},
  },
  {
    kind: "simulation", display: "Simulation",
    inputs: [port("rtl", "rtl_bundle", true), port("testbench", "testbench", true)],
    outputs: [out("results", "test_results")],
    execution_stage: "simulation", verdict_source: true, requires_approval: false,
    requires_simulation_evidence: false, consumes_revision: true, readiness: "not_ready", config_schema: {},
  },
];

const graph: IdeWorkflowGraph = {
  schema: 1,
  nodes: [
    { id: "analysis_1", kind: "analysis", label: "Read RTL", gate: "all", config: {}, position: { x: 40, y: 40 } },
    { id: "simulation_1", kind: "simulation", label: "", gate: "any", config: {}, position: { x: 320, y: 40 } },
  ],
  data_edges: [{ source: "analysis_1", from: "rtl", target: "simulation_1", to: "rtl" }],
  control_edges: [{ source: "analysis_1", target: "simulation_1", trigger: "on_success" }],
};

function setup(overrides: Partial<ComponentProps<typeof WorkflowSurface>> = {}) {
  const onSelect = vi.fn();
  const onMoveNode = vi.fn();
  const onLink = vi.fn();
  const selection: WorkflowSurfaceSelection = { nodeId: null, dataKey: null, controlKey: null };
  const result = render(<WorkflowSurface
    graph={graph}
    capabilities={capabilities}
    selection={selection}
    runtime={null}
    blockedNodes={new Set()}
    errorNodes={new Set()}
    readOnly={false}
    onSelect={onSelect}
    onMoveNode={onMoveNode}
    onLink={onLink}
    {...overrides}
  />);
  const all = (selector: string) => Array.from(result.container.querySelectorAll(selector));
  return { ...result, all, onSelect, onMoveNode, onLink };
}

it("renders a labelled group per node and falls back to the id as its title", () => {
  const { all } = setup();
  const nodes = all("g.workflow-node");
  expect(nodes).toHaveLength(2);
  expect(nodes[0]!.getAttribute("aria-label")).toBe("analysis_1 (analysis)");
  // 没有 label 的节点显示 id，而不是空白：草稿里空 label 是合法状态。
  expect(all("text.workflow-node-title").map((node) => node.textContent)).toEqual(["Read RTL", "simulation_1"]);
  expect(all("text.workflow-node-sub").map((node) => node.textContent))
    .toEqual(["analysis · all upstream", "simulation · any upstream"]);
});

it("draws one path per resolvable edge in its own style", () => {
  const { all } = setup();
  expect(all("path.workflow-link-data")).toHaveLength(1);
  expect(all("path.workflow-link-control")).toHaveLength(1);
  expect(all("path.workflow-link")[0]!.getAttribute("marker-end")).toBe("url(#cda-workflow-arrow)");
});

it("skips an edge whose endpoint is no longer on the canvas", () => {
  const { all } = setup({
    graph: {
      ...graph,
      data_edges: [{ source: "analysis_1", from: "rtl", target: "ghost_node", to: "rtl" }],
    },
  });
  expect(all("path.workflow-link-data")).toHaveLength(0);
});

it("keeps environment blocks visually apart from structural errors", () => {
  const { all } = setup({ blockedNodes: new Set(["analysis_1"]), errorNodes: new Set(["simulation_1"]) });
  const [analysis, simulation] = all("g.workflow-node");
  expect(analysis!.classList.contains("workflow-node-blocked")).toBe(true);
  expect(analysis!.classList.contains("workflow-node-error")).toBe(false);
  expect(simulation!.classList.contains("workflow-node-error")).toBe(true);
});

it("marks tooling readiness per node instead of one global warning", () => {
  const { all } = setup();
  expect(all("circle.workflow-readiness-ready")).toHaveLength(1);
  expect(all("circle.workflow-readiness-not_ready")).toHaveLength(1);
});

it("labels only the nodes the selected run actually reported", () => {
  const { all } = setup({ runtime: { byNode: { analysis_1: { state: "passed", label: "passed" } } } });
  const labels = all("text.workflow-node-runtime").map((node) => node.textContent);
  expect(labels).toEqual(["run: passed"]);
});

it("starts a data link on the source output and finishes it on the target input", () => {
  const { all, onLink } = setup();
  fireEvent.mouseDown(all("circle.workflow-port-out")[0]!);
  fireEvent.mouseDown(all("circle.workflow-port-in")[0]!);
  expect(onLink).toHaveBeenCalledTimes(1);
  expect(onLink).toHaveBeenCalledWith("data", {
    source: "analysis_1", from: "rtl", target: "simulation_1", to: "rtl",
  });
});

it("pairs two control ports into an on_success trigger", () => {
  const { all, onLink } = setup();
  fireEvent.mouseDown(all("circle.workflow-port-control")[0]!);
  fireEvent.mouseDown(all("circle.workflow-port-control")[1]!);
  expect(onLink).toHaveBeenCalledWith("control", {
    source: "analysis_1", target: "simulation_1", trigger: "on_success",
  });
});

it("shows the pending end and lets the user back out without emitting anything", () => {
  const { all, onLink } = setup();
  fireEvent.mouseDown(all("circle.workflow-port-out")[0]!);
  expect(screen.getByRole("status").textContent).toContain("analysis_1.rtl");
  expect(all("circle.workflow-port-pending")).toHaveLength(1);
  fireEvent.click(screen.getByRole("button", { name: "Cancel link" }));
  expect(onLink).not.toHaveBeenCalled();
  expect(screen.queryByRole("status")).toBeNull();
});

it("restarts the pending link when the user switches link kind", () => {
  const { all, onLink } = setup();
  fireEvent.mouseDown(all("circle.workflow-port-out")[0]!);
  fireEvent.mouseDown(all("circle.workflow-port-control")[1]!);
  expect(onLink).not.toHaveBeenCalled();
  expect(screen.getByRole("status").textContent).toContain("Control link");
});

it("refuses edits in read-only playback but keeps the shown graph intact", () => {
  const { all, onLink, onSelect } = setup({ readOnly: true, selection: { nodeId: "simulation_1", dataKey: null, controlKey: null } });
  fireEvent.mouseDown(all("circle.workflow-port-out")[0]!);
  fireEvent.mouseDown(all("circle.workflow-port-in")[0]!);
  expect(onLink).not.toHaveBeenCalled();
  expect(all("circle.workflow-port-pending")).toHaveLength(0);
  expect(all("path.workflow-link-data")).toHaveLength(1);
  expect(all("g.workflow-node-selected")).toHaveLength(1);
  // 只读下点节点仍然选中，不能因为冒泡把自己清空。
  fireEvent.mouseDown(all("g.workflow-node")[0]!);
  expect(onSelect).toHaveBeenCalledWith({ nodeId: "analysis_1", dataKey: null, controlKey: null });
});

it("selects a node from the keyboard so the canvas is reachable without a mouse", () => {
  const { all, onSelect } = setup();
  fireEvent.keyDown(all("g.workflow-node")[0]!, { key: "Enter" });
  expect(onSelect).toHaveBeenCalledWith({ nodeId: "analysis_1", dataKey: null, controlKey: null });
});

it("selects an edge from the path itself and highlights the caller's choice", () => {
  const dataKey = "analysis_1.rtl->simulation_1.rtl";
  const { all, onSelect } = setup({ selection: { nodeId: null, dataKey, controlKey: null } });
  const [path] = all("path.workflow-link-data");
  fireEvent.mouseDown(path!);
  expect(onSelect).toHaveBeenCalledWith({ nodeId: null, dataKey, controlKey: null });
  expect(path!.classList.contains("workflow-link-selected")).toBe(true);
});

it("clears the selection when the empty canvas is clicked", () => {
  const { onSelect, all } = setup();
  fireEvent.mouseDown(all("svg.workflow-canvas")[0]!);
  expect(onSelect).toHaveBeenCalledWith({ nodeId: null, dataKey: null, controlKey: null });
});

it("keeps the zoom readout in sync with the transform it applies", () => {
  const { all } = setup();
  expect(screen.getByText("Zoom 100%")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Zoom in" }));
  expect(screen.getByText("Zoom 115%")).toBeTruthy();
  // 变换必须真的跟着读数走，否则只是改了个标签。
  expect(all("g[transform^='translate(24 24) scale(1.15']")).toHaveLength(1);
  fireEvent.click(screen.getByRole("button", { name: "Zoom out" }));
  expect(screen.getByText("Zoom 100%")).toBeTruthy();
});
