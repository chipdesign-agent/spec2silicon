import { expect, it } from "vitest";

import type {
  IdeNodePortInput,
  IdeNodePortOutput,
  IdeWorkflowCapability,
  IdeWorkflowGraph,
  IdeWorkflowNodeKind,
} from "../../api/ideVerification";
import {
  WORKFLOW_MAX_NODES,
  addNode,
  cloneGraph,
  connectControl,
  connectData,
  controlEdgeKey,
  dataEdgeKey,
  defaultConfig,
  disconnectData,
  findNode,
  graphEquals,
  layoutFromBatches,
  moveNode,
  nextNodeId,
  orderBatches,
  patchNode,
  removeNode,
  renameNode,
  setTrigger,
  starterGraph,
  structureEquals,
  wouldCreateCycle,
} from "./model";

function cap(
  kind: IdeWorkflowNodeKind,
  options: Partial<IdeWorkflowCapability> = {},
): IdeWorkflowCapability {
  return {
    kind,
    display: kind.replace(/_/g, " "),
    inputs: options.inputs ?? [],
    outputs: options.outputs ?? [],
    execution_stage: kind === "rtl_patch" ? null : kind,
    verdict_source: options.verdict_source ?? true,
    requires_approval: options.requires_approval ?? false,
    requires_simulation_evidence: options.requires_simulation_evidence ?? false,
    consumes_revision: options.consumes_revision ?? true,
    readiness: options.readiness ?? "ready",
    config_schema: options.config_schema ?? {},
  };
}

const port = (name: string, artifact: string, required = false): IdeNodePortInput => ({
  port: name, artifact_type: artifact, required,
});
const out = (name: string, artifact: string): IdeNodePortOutput => ({ port: name, artifact_type: artifact });

/**
 * 端口语义照抄服务端 catalogue 的形状：analysis 交出 rtl_bundle，
 * lint 产出 lint_report，simulation 产出 test_results，coverage 只吃 test_results。
 */
const capabilities: IdeWorkflowCapability[] = [
  cap("analysis", { outputs: [out("rtl", "rtl_bundle")] }),
  cap("lint", {
    inputs: [port("rtl", "rtl_bundle", true)],
    outputs: [out("report", "lint_report")],
  }),
  cap("simulation", {
    inputs: [port("rtl", "rtl_bundle", true), port("testbench", "testbench", true)],
    outputs: [out("results", "test_results")],
    config_schema: {
      properties: {
        max_attempts: { type: "integer", default: 3, minimum: 1, maximum: 5 },
        trace: { type: "boolean", default: true },
        seed: { type: "integer" },
      },
    },
  }),
  cap("coverage", { inputs: [port("results", "test_results")], outputs: [out("report", "coverage_report")] }),
  cap("rtl_patch", {
    inputs: [port("diagnosis", "diagnosis")],
    outputs: [out("patch", "rtl_bundle")],
    verdict_source: false,
    requires_approval: true,
  }),
];

function graphWith(...kinds: IdeWorkflowNodeKind[]): IdeWorkflowGraph {
  let graph: IdeWorkflowGraph = { schema: 1, nodes: [], data_edges: [], control_edges: [] };
  kinds.forEach((kind) => {
    graph = addNode(graph, kind, capabilities).graph;
  });
  return graph;
}

it("refuses node kinds the server catalogue does not advertise", () => {
  const result = addNode({ schema: 1, nodes: [], data_edges: [], control_edges: [] }, "openroad", capabilities);
  expect(result.error).toMatch(/not in the server catalogue/);
  expect(result.graph.nodes).toHaveLength(0);
});

it("derives ids from the kind and keeps them unique without randomness", () => {
  const graph = graphWith("lint", "lint", "lint");
  expect(graph.nodes.map((node) => node.id)).toEqual(["lint_1", "lint_2", "lint_3"]);
  expect(nextNodeId(graph, "lint")).toBe("lint_4");
});

it("seeds node config only from schema defaults it can render", () => {
  const graph = graphWith("simulation");
  expect(graph.nodes[0]!.config).toEqual({ max_attempts: 3, trace: true });
  // 没有 default 的字段不能凭空造一个值，否则等于前端替服务端做决定。
  expect("seed" in graph.nodes[0]!.config).toBe(false);
  expect(defaultConfig(null)).toEqual({});
});

it("stops adding nodes once the shared server ceiling is reached", () => {
  const base = graphWith("lint");
  const full: IdeWorkflowGraph = {
    ...base,
    nodes: Array.from({ length: WORKFLOW_MAX_NODES }, (_, index) => ({
      ...base.nodes[0]!, id: `lint_${index}`,
    })),
  };
  const added = addNode(full, "lint", capabilities);
  expect(added.error).toMatch(/at most 64 nodes/);
  expect(added.graph).toBe(full);
});

it("drops edges that would dangle when a node is removed", () => {
  const base = graphWith("analysis", "lint");
  const wired = connectData(base, capabilities, {
    source: base.nodes[0]!.id, from: "rtl", target: base.nodes[1]!.id, to: "rtl",
  });
  expect(wired.error).toBeNull();
  const removed = removeNode(wired.graph, base.nodes[0]!.id);
  expect(removed.graph.nodes.map((node) => node.id)).toEqual(["lint_1"]);
  expect(removed.graph.data_edges).toHaveLength(0);
  expect(removeNode(base, "missing_node").error).toMatch(/not on the canvas/);
});

it("rounds dragged positions and rejects coordinates off the canvas", () => {
  const base = graphWith("lint");
  const moved = moveNode(base, base.nodes[0]!.id, { x: 12.7, y: -30.4 });
  expect(moved.graph.nodes[0]!.position).toEqual({ x: 13, y: -30 });
  expect(moveNode(base, base.nodes[0]!.id, { x: 2_000_000, y: 0 }).error).toMatch(/outside the allowed canvas range/);
});

it("refuses a label longer than the stored field width", () => {
  const base = graphWith("lint");
  expect(patchNode(base, base.nodes[0]!.id, { label: "x".repeat(121) }).error).toMatch(/120 characters/);
  expect(patchNode(base, base.nodes[0]!.id, { gate: "any" }).graph.nodes[0]!.gate).toBe("any");
});

it("carries every edge over when a node is renamed", () => {
  const base = graphWith("analysis", "lint");
  const source = base.nodes[0]!.id;
  const target = base.nodes[1]!.id;
  const wired = connectData(base, capabilities, { source, from: "rtl", target, to: "rtl" });
  const triggered = connectControl(wired.graph, capabilities, { source, target, trigger: "on_success" });
  const renamed = renameNode(triggered.graph, source, "rtl_source");
  expect(renamed.error).toBeNull();
  expect(renamed.graph.data_edges[0]).toMatchObject({ source: "rtl_source", target });
  expect(renamed.graph.control_edges[0]).toMatchObject({ source: "rtl_source" });
  expect(findNode(renamed.graph, source)).toBeNull();
});

it("rejects renames that would collide or produce an unusable id", () => {
  const base = graphWith("lint", "simulation");
  const other = base.nodes[1]!.id;
  expect(renameNode(base, base.nodes[0]!.id, other).error).toMatch(/already used/);
  expect(renameNode(base, base.nodes[0]!.id, "Bad Id").error).toMatch(/must be lowercase/);
  expect(renameNode(base, "ghost", "ok_id").error).toMatch(/not on the canvas/);
  // 改名成当前值是幂等操作，不能报「已被占用」。
  expect(renameNode(base, base.nodes[0]!.id, base.nodes[0]!.id).error).toBeNull();
});

it("accepts a matching artifact type and refuses a mismatched one", () => {
  const ok = graphWith("analysis", "simulation");
  expect(connectData(ok, capabilities, {
    source: ok.nodes[0]!.id, from: "rtl", target: ok.nodes[1]!.id, to: "rtl",
  }).error).toBeNull();
  const wrong = graphWith("lint", "simulation");
  const blocked = connectData(wrong, capabilities, {
    source: wrong.nodes[0]!.id, from: "report", target: wrong.nodes[1]!.id, to: "testbench",
  });
  expect(blocked.error).toMatch(/Artifact type mismatch/);
});

it("keeps a required input driven by exactly one node", () => {
  const base = graphWith("analysis", "analysis", "simulation");
  const [first, second, simulation] = base.nodes;
  const linked = connectData(base, capabilities, {
    source: first!.id, from: "rtl", target: simulation!.id, to: "rtl",
  });
  expect(linked.error).toBeNull();
  expect(connectData(linked.graph, capabilities, {
    source: second!.id, from: "rtl", target: simulation!.id, to: "rtl",
  }).error).toMatch(/already driven by another node/);
  expect(connectData(linked.graph, capabilities, {
    source: first!.id, from: "rtl", target: simulation!.id, to: "rtl",
  }).error).toMatch(/already exists/);
});

it("names the port when the edge points at something that does not exist", () => {
  const base = graphWith("analysis", "lint");
  const [source, target] = base.nodes;
  expect(connectData(base, capabilities, { source: source!.id, from: "rtl", target: source!.id, to: "rtl" }).error)
    .toMatch(/itself/);
  expect(connectData(base, capabilities, { source: source!.id, from: "rtl", target: "ghost", to: "rtl" }).error)
    .toMatch(/must already exist/);
  expect(connectData(base, capabilities, { source: source!.id, from: "nope", target: target!.id, to: "rtl" }).error)
    .toMatch(/"nope" is not an output port/);
  expect(connectData(base, capabilities, { source: source!.id, from: "rtl", target: target!.id, to: "nope" }).error)
    .toMatch(/"nope" is not an input port/);
});

it("treats control edges as dependencies when checking for cycles", () => {
  const base = graphWith("analysis", "simulation", "coverage");
  const [analysis, simulation, coverage] = base.nodes;
  const up = connectData(base, capabilities, {
    source: analysis!.id, from: "rtl", target: simulation!.id, to: "rtl",
  });
  const down = connectData(up.graph, capabilities, {
    source: simulation!.id, from: "results", target: coverage!.id, to: "results",
  });
  expect(down.error).toBeNull();
  const back = connectControl(down.graph, capabilities, {
    source: coverage!.id, target: analysis!.id, trigger: "on_terminal",
  });
  expect(back.error).toMatch(/create a cycle/);
  expect(wouldCreateCycle(down.graph, coverage!.id, analysis!.id)).toBe(true);
  expect(wouldCreateCycle(down.graph, analysis!.id, coverage!.id)).toBe(false);
});

it("only allows on_failure to be triggered by a node that produces a real verdict", () => {
  const base = graphWith("simulation", "rtl_patch");
  const [simulation, patch] = base.nodes;
  expect(connectControl(base, capabilities, {
    source: patch!.id, target: simulation!.id, trigger: "on_failure",
  }).error).toMatch(/does not produce a real verdict/);
  expect(connectControl(base, capabilities, {
    source: patch!.id, target: simulation!.id, trigger: "on_terminal",
  }).error).toBeNull();
  expect(connectControl(base, capabilities, {
    source: patch!.id, target: patch!.id, trigger: "on_success",
  }).error).toMatch(/cannot trigger the node it starts from/);
});

it("replaces a trigger in place and refuses to duplicate the pair", () => {
  const base = graphWith("lint", "simulation");
  const [lint, simulation] = base.nodes;
  const added = connectControl(base, capabilities, { source: lint!.id, target: simulation!.id, trigger: "on_success" });
  const key = controlEdgeKey({ source: lint!.id, target: simulation!.id, trigger: "on_success" });
  const replaced = setTrigger(added.graph, key, "on_terminal");
  expect(replaced.error).toBeNull();
  expect(replaced.graph.control_edges[0]!.trigger).toBe("on_terminal");
  expect(connectControl(replaced.graph, capabilities, {
    source: lint!.id, target: simulation!.id, trigger: "on_terminal",
  }).error).toMatch(/already exists/);
  expect(setTrigger(added.graph, "nope~>nothing[on_success]", "on_failure").error)
    .toMatch(/no longer on the canvas/);
});

it("keys edges by their port and trigger identity", () => {
  expect(dataEdgeKey({ source: "a", from: "report", target: "b", to: "rtl" })).toBe("a.report->b.rtl");
  expect(controlEdgeKey({ source: "a", target: "b", trigger: "on_failure" })).toBe("a~>b[on_failure]");
  const base = graphWith("analysis", "simulation");
  const [source, target] = base.nodes;
  const wired = connectData(base, capabilities, { source: source!.id, from: "rtl", target: target!.id, to: "rtl" });
  const removed = disconnectData(wired.graph, dataEdgeKey(wired.graph.data_edges[0]!));
  expect(removed.graph.data_edges).toHaveLength(0);
  expect(disconnectData(wired.graph, "unknown.key").graph.data_edges).toHaveLength(1);
});

it("batches nodes in the same deterministic order the compiler uses", () => {
  const base = graphWith("coverage", "analysis", "simulation");
  const [coverage, analysis, simulation] = base.nodes;
  const up = connectData(base, capabilities, {
    source: analysis!.id, from: "rtl", target: simulation!.id, to: "rtl",
  });
  const down = connectData(up.graph, capabilities, {
    source: simulation!.id, from: "results", target: coverage!.id, to: "results",
  });
  expect(orderBatches(down.graph)).toEqual([[analysis!.id], [simulation!.id], [coverage!.id]]);
});

it("sorts independent nodes by id inside one batch", () => {
  const base = graphWith("lint", "lint");
  expect(orderBatches(base)).toEqual([["lint_1", "lint_2"]]);
});

it("still lays out a cyclic graph instead of dropping nodes", () => {
  const base = graphWith("lint", "simulation");
  const [lint, simulation] = base.nodes;
  // 直接构造带环图：画布编辑函数会拒环，这里要验证的是布局对脏草稿的容错。
  const cyclic: IdeWorkflowGraph = {
    schema: 1,
    nodes: [simulation!, lint!],
    data_edges: [],
    control_edges: [
      { source: lint!.id, target: simulation!.id, trigger: "on_success" },
      { source: simulation!.id, target: lint!.id, trigger: "on_failure" },
    ],
  };
  const batches = orderBatches(cyclic);
  expect(batches).toEqual([[lint!.id, simulation!.id]]);
  expect(new Set(batches.flat()).size).toBe(2);
});

it("places batches in columns independent of node order", () => {
  const base = graphWith("lint", "simulation");
  const [lint, simulation] = base.nodes;
  const laid = layoutFromBatches(base, [[lint!.id], [simulation!.id]]);
  expect(laid.nodes.map((node) => node.position)).toEqual([{ x: 60, y: 60 }, { x: 340, y: 60 }]);
  const scrambled: IdeWorkflowGraph = { ...base, nodes: [...base.nodes].reverse() };
  const relaid = layoutFromBatches(scrambled, [[lint!.id], [simulation!.id]]);
  expect(relaid.nodes.find((node) => node.id === lint!.id)!.position).toEqual({ x: 60, y: 60 });
  expect(relaid.nodes.find((node) => node.id === simulation!.id)!.position).toEqual({ x: 340, y: 60 });
});

it("ignores layout when comparing structure but not when comparing the draft", () => {
  const base = graphWith("lint", "simulation");
  const [lint, simulation] = base.nodes;
  const wired = connectControl(base, capabilities, { source: lint!.id, target: simulation!.id, trigger: "on_success" });
  const dragged = moveNode(wired.graph, simulation!.id, { x: 900, y: 900 });
  expect(structureEquals(wired.graph, dragged.graph)).toBe(true);
  expect(graphEquals(wired.graph, dragged.graph)).toBe(false);
  const relabelled = patchNode(wired.graph, lint!.id, { label: "strict lint" });
  expect(structureEquals(wired.graph, relabelled.graph)).toBe(false);
});

it("does not mutate the graph it was given", () => {
  const base = graphWith("lint");
  const snapshot = JSON.stringify(base);
  addNode(base, "lint", capabilities);
  removeNode(base, base.nodes[0]!.id);
  expect(JSON.stringify(base)).toBe(snapshot);
  const copy = cloneGraph(base);
  copy.nodes[0]!.config.injected = true;
  expect(base.nodes[0]!.config.injected).toBeUndefined();
});

it("only builds the lint to simulation skeleton when both kinds exist", () => {
  const seeded = starterGraph(capabilities);
  expect(seeded).not.toBeNull();
  expect(seeded!.nodes.map((node) => node.kind)).toEqual(["lint", "simulation"]);
  expect(seeded!.control_edges).toEqual([{ source: "lint_1", target: "simulation_1", trigger: "on_success" }]);
  expect(starterGraph(capabilities.filter((entry) => entry.kind !== "lint"))).toBeNull();
  expect(starterGraph([])).toBeNull();
});
