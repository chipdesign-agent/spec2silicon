/**
 * verification-workflow@1 的画布侧纯函数：节点/边的增删改与本地可预判的接线规则。
 *
 * 刻意与 RTL 结构画布的 `lib/blockdiagram/*` 完全分离：不同的节点种类、
 * 不同的端口语义、不同的摘要规则（方案 §3.1「两个 Canvas 独立图模型」）。
 * 这里只做**编辑期**约束（能不能连、会不会成环、有没有超出上限），
 * 判定真相始终来自服务端 `workflow/validate` 与发布时的 compile DAG——
 * 本地放行不代表可以发布，本地报错也不必然是环境未就绪。
 */
import type {
  IdeControlEdge,
  IdeControlTrigger,
  IdeDataEdge,
  IdeNodePortInput,
  IdeNodePortOutput,
  IdeWorkflowCapability,
  IdeWorkflowGraph,
  IdeWorkflowNode,
  IdeWorkflowNodeKind,
  IdeWorkflowPosition,
} from "../../api/ideVerification";

/** 与服务端 workflow_models 同一组安全边界，写死两份是故意的：超界要在本地就拦住。 */
export const WORKFLOW_MAX_NODES = 64;
export const WORKFLOW_MAX_EDGES = 512;
export const WORKFLOW_NODE_SPACING_X = 280;
export const WORKFLOW_NODE_SPACING_Y = 150;

const NODE_ID = /^[a-z][a-z0-9_-]{0,47}$/;

export interface WorkflowMutation {
  graph: IdeWorkflowGraph;
  /** 拒绝原因；为空表示这次编辑本地可接受。 */
  error: string | null;
}

export function emptyGraph(): IdeWorkflowGraph {
  return { schema: 1, nodes: [], data_edges: [], control_edges: [] };
}

export function cloneGraph(graph: IdeWorkflowGraph): IdeWorkflowGraph {
  return {
    schema: 1,
    nodes: graph.nodes.map((node) => ({
      ...node,
      config: { ...node.config },
      position: node.position ? { ...node.position } : null,
    })),
    data_edges: graph.data_edges.map((edge) => ({ ...edge })),
    control_edges: graph.control_edges.map((edge) => ({ ...edge })),
  };
}

export function findNode(graph: IdeWorkflowGraph, nodeId: string): IdeWorkflowNode | null {
  return graph.nodes.find((node) => node.id === nodeId) ?? null;
}

export function capabilityFor(
  capabilities: readonly IdeWorkflowCapability[],
  kind: IdeWorkflowNodeKind,
): IdeWorkflowCapability | null {
  return capabilities.find((entry) => entry.kind === kind) ?? null;
}

export function nodeOutputs(
  capabilities: readonly IdeWorkflowCapability[],
  kind: IdeWorkflowNodeKind,
): IdeNodePortOutput[] {
  return capabilityFor(capabilities, kind)?.outputs ?? [];
}

export function nodeInputs(
  capabilities: readonly IdeWorkflowCapability[],
  kind: IdeWorkflowNodeKind,
): IdeNodePortInput[] {
  return capabilityFor(capabilities, kind)?.inputs ?? [];
}

/** 节点 ID 由 kind 派生，保证小写且可读；重复时追加序号而不是随机串。 */
export function nextNodeId(graph: IdeWorkflowGraph, kind: IdeWorkflowNodeKind): string {
  const base = kind.replace(/[^a-z0-9_-]/g, "_").slice(0, 40);
  const taken = new Set(graph.nodes.map((node) => node.id));
  for (let index = 1; index <= 999; index += 1) {
    const candidate = `${base}_${index}`;
    if (!taken.has(candidate)) {
      return candidate;
    }
  }
  return `${base}_${Date.now() % 100000}`;
}

/** 新节点落点：优先用当前节点数的行列，避免全部叠在原点。 */
export function autoPosition(count: number): IdeWorkflowPosition {
  return {
    x: 60 + (count % 4) * WORKFLOW_NODE_SPACING_X,
    y: 60 + Math.floor(count / 4) * WORKFLOW_NODE_SPACING_Y,
  };
}

export function addNode(
  graph: IdeWorkflowGraph,
  kind: IdeWorkflowNodeKind,
  capabilities: readonly IdeWorkflowCapability[],
  position?: IdeWorkflowPosition,
): WorkflowMutation {
  if (graph.nodes.length >= WORKFLOW_MAX_NODES) {
    return { graph, error: `A workflow holds at most ${WORKFLOW_MAX_NODES} nodes.` };
  }
  if (!capabilityFor(capabilities, kind)) {
    return { graph, error: `Node kind "${kind}" is not in the server catalogue.` };
  }
  const id = nextNodeId(graph, kind);
  const node: IdeWorkflowNode = {
    id,
    kind,
    label: capabilityFor(capabilities, kind)?.display ?? kind,
    gate: "all",
    config: defaultConfig(capabilityFor(capabilities, kind)),
    position: position ?? autoPosition(graph.nodes.length),
  };
  return { graph: { ...graph, nodes: [...graph.nodes, node] }, error: null };
}

/** 配置默认值取自服务端 JSON Schema：本地不硬编码某个节点的字段。 */
export function defaultConfig(capability: IdeWorkflowCapability | null): Record<string, unknown> {
  const properties = capability?.config_schema?.properties ?? {};
  const defaults: Record<string, unknown> = {};
  Object.entries(properties).forEach(([key, schema]) => {
    if (schema.default !== undefined && (schema.type === "integer" || schema.type === "number"
      || schema.type === "boolean" || schema.type === "string")) {
      defaults[key] = schema.default;
    }
  });
  return defaults;
}

export function removeNode(graph: IdeWorkflowGraph, nodeId: string): WorkflowMutation {
  if (!findNode(graph, nodeId)) {
    return { graph, error: `Node "${nodeId}" is not on the canvas.` };
  }
  return {
    graph: {
      ...graph,
      nodes: graph.nodes.filter((node) => node.id !== nodeId),
      data_edges: graph.data_edges.filter((edge) => edge.source !== nodeId && edge.target !== nodeId),
      control_edges: graph.control_edges.filter((edge) => edge.source !== nodeId && edge.target !== nodeId),
    },
    error: null,
  };
}

export function moveNode(
  graph: IdeWorkflowGraph,
  nodeId: string,
  position: IdeWorkflowPosition,
): WorkflowMutation {
  if (!findNode(graph, nodeId)) {
    return { graph, error: `Node "${nodeId}" is not on the canvas.` };
  }
  const x = Math.round(position.x);
  const y = Math.round(position.y);
  if (Math.abs(x) > 1_000_000 || Math.abs(y) > 1_000_000) {
    return { graph, error: "Node position is outside the allowed canvas range." };
  }
  return {
    graph: {
      ...graph,
      nodes: graph.nodes.map((node) => (node.id === nodeId ? { ...node, position: { x, y } } : node)),
    },
    error: null,
  };
}

export function patchNode(
  graph: IdeWorkflowGraph,
  nodeId: string,
  changes: Partial<Pick<IdeWorkflowNode, "label" | "gate" | "config">>,
): WorkflowMutation {
  const node = findNode(graph, nodeId);
  if (!node) {
    return { graph, error: `Node "${nodeId}" is not on the canvas.` };
  }
  if (changes.label !== undefined && changes.label.length > 120) {
    return { graph, error: "Node label is limited to 120 characters." };
  }
  return {
    graph: {
      ...graph,
      nodes: graph.nodes.map((item) => (item.id === nodeId ? { ...item, ...changes } : item)),
    },
    error: null,
  };
}

/** 改节点 ID 必须同步搬运所有入边与出边，否则草稿会留下悬空引用。 */
export function renameNode(graph: IdeWorkflowGraph, nodeId: string, nextId: string): WorkflowMutation {
  const node = findNode(graph, nodeId);
  const trimmed = nextId.trim();
  if (!node) {
    return { graph, error: `Node "${nodeId}" is not on the canvas.` };
  }
  if (!NODE_ID.test(trimmed)) {
    return { graph, error: "Node id must be lowercase and start with a letter (max 48 chars)." };
  }
  if (trimmed !== nodeId && graph.nodes.some((item) => item.id === trimmed)) {
    return { graph, error: `Node id "${trimmed}" is already used.` };
  }
  return {
    graph: {
      ...graph,
      nodes: graph.nodes.map((item) => (item.id === nodeId ? { ...item, id: trimmed } : item)),
      data_edges: graph.data_edges.map((edge) => ({
        ...edge,
        source: edge.source === nodeId ? trimmed : edge.source,
        target: edge.target === nodeId ? trimmed : edge.target,
      })),
      control_edges: graph.control_edges.map((edge) => ({
        ...edge,
        source: edge.source === nodeId ? trimmed : edge.source,
        target: edge.target === nodeId ? trimmed : edge.target,
      })),
    },
    error: null,
  };
}

export function dataEdgeKey(edge: Pick<IdeDataEdge, "source" | "from" | "target" | "to">): string {
  return `${edge.source}.${edge.from}->${edge.target}.${edge.to}`;
}

export function controlEdgeKey(edge: Pick<IdeControlEdge, "source" | "target" | "trigger">): string {
  return `${edge.source}~>${edge.target}[${edge.trigger}]`;
}

/**
 * 数据边本地预检：端口存在、类型相符、单驱动、不重复、不成环、不超界。
 * 服务端会用同一组规则给出精确诊断，这里只是让画布不必等到保存才发现接错。
 */
export function connectData(
  graph: IdeWorkflowGraph,
  capabilities: readonly IdeWorkflowCapability[],
  edge: IdeDataEdge,
): WorkflowMutation {
  if (graph.data_edges.length + graph.control_edges.length >= WORKFLOW_MAX_EDGES * 2) {
    return { graph, error: `A workflow holds at most ${WORKFLOW_MAX_EDGES} edges per kind.` };
  }
  if (edge.source === edge.target) {
    return { graph, error: "A data edge cannot connect a node to itself." };
  }
  const source = findNode(graph, edge.source);
  const target = findNode(graph, edge.target);
  if (!source || !target) {
    return { graph, error: "Both ends of a data edge must already exist." };
  }
  const output = nodeOutputs(capabilities, source.kind).find((port) => port.port === edge.from);
  if (!output) {
    return { graph, error: `"${edge.from}" is not an output port of ${source.id}.` };
  }
  const input = nodeInputs(capabilities, target.kind).find((port) => port.port === edge.to);
  if (!input) {
    return { graph, error: `"${edge.to}" is not an input port of ${target.id}.` };
  }
  if (output.artifact_type !== input.artifact_type) {
    return {
      graph,
      error: `Artifact type mismatch: ${output.artifact_type} cannot feed ${input.artifact_type}.`,
    };
  }
  if (graph.data_edges.some((item) => dataEdgeKey(item) === dataEdgeKey(edge))) {
    return { graph, error: "This data edge already exists." };
  }
  if (graph.data_edges.some((item) => item.target === edge.target && item.to === edge.to)) {
    return { graph, error: `${target.id}.${edge.to} is already driven by another node.` };
  }
  if (wouldCreateCycle(graph, edge.source, edge.target)) {
    return { graph, error: "This connection would create a cycle in the workflow." };
  }
  return { graph: { ...graph, data_edges: [...graph.data_edges, edge] }, error: null };
}

/**
 * 控制边本地预检：只有会产出真实判定的节点才能挂 on_failure，
 * 这条规则与发布校验同源（服务端诊断码 control_trigger_unsupported）。
 */
export function connectControl(
  graph: IdeWorkflowGraph,
  capabilities: readonly IdeWorkflowCapability[],
  edge: IdeControlEdge,
): WorkflowMutation {
  if (edge.source === edge.target) {
    return { graph, error: "A control edge cannot trigger the node it starts from." };
  }
  const source = findNode(graph, edge.source);
  const target = findNode(graph, edge.target);
  if (!source || !target) {
    return { graph, error: "Both ends of a control edge must already exist." };
  }
  if (graph.control_edges.some((item) => controlEdgeKey(item) === controlEdgeKey(edge))) {
    return { graph, error: "This control edge already exists." };
  }
  if (edge.trigger === "on_failure") {
    const spec = capabilityFor(capabilities, source.kind);
    if (!spec?.verdict_source) {
      return {
        graph,
        error: `${source.id} does not produce a real verdict, so on_failure is not available.`,
      };
    }
  }
  if (wouldCreateCycle(graph, edge.source, edge.target)) {
    return { graph, error: "This trigger would create a cycle in the workflow." };
  }
  return { graph: { ...graph, control_edges: [...graph.control_edges, edge] }, error: null };
}

export function disconnectData(graph: IdeWorkflowGraph, key: string): WorkflowMutation {
  return { graph: { ...graph, data_edges: graph.data_edges.filter((edge) => dataEdgeKey(edge) !== key) }, error: null };
}

export function disconnectControl(graph: IdeWorkflowGraph, key: string): WorkflowMutation {
  return {
    graph: { ...graph, control_edges: graph.control_edges.filter((edge) => controlEdgeKey(edge) !== key) },
    error: null,
  };
}

export function setTrigger(
  graph: IdeWorkflowGraph,
  key: string,
  trigger: IdeControlTrigger,
): WorkflowMutation {
  const current = graph.control_edges.find((edge) => controlEdgeKey(edge) === key);
  if (!current) {
    return { graph, error: "That control edge is no longer on the canvas." };
  }
  const replaced: IdeControlEdge = { ...current, trigger };
  if (graph.control_edges.some((edge) => controlEdgeKey(edge) === controlEdgeKey(replaced))) {
    return { graph, error: "This trigger already exists between the two nodes." };
  }
  return {
    graph: {
      ...graph,
      control_edges: graph.control_edges.map((edge) => (controlEdgeKey(edge) === key ? replaced : edge)),
    },
    error: null,
  };
}

/** 环检测覆盖数据边与控制边的并集，与服务端 _find_cycle 的判定范围一致。 */
export function wouldCreateCycle(graph: IdeWorkflowGraph, source: string, target: string): boolean {
  if (source === target) {
    return true;
  }
  const adjacency = new Map<string, string[]>();
  graph.nodes.forEach((node) => adjacency.set(node.id, []));
  graph.data_edges.forEach((edge) => adjacency.get(edge.source)?.push(edge.target));
  graph.control_edges.forEach((edge) => adjacency.get(edge.source)?.push(edge.target));
  const pending = [target];
  const seen = new Set<string>();
  while (pending.length) {
    const current = pending.pop() as string;
    if (current === source) {
      return true;
    }
    if (seen.has(current)) {
      continue;
    }
    seen.add(current);
    (adjacency.get(current) ?? []).forEach((next) => pending.push(next));
  }
  return false;
}

/**
 * 本地确定性分批：与服务端 compile() 同一规则（按名字排序的 Kahn），
 * 因此 Auto layout 不依赖先点过一次校验；真正的 DAG 真相仍以服务端为准。
 */
export function orderBatches(graph: IdeWorkflowGraph): string[][] {
  const ids = graph.nodes.map((node) => node.id).sort();
  const indegree = new Map(ids.map((id) => [id, 0]));
  const downstream = new Map<string, Set<string>>(ids.map((id) => [id, new Set<string>()]));
  const pairs = [
    ...graph.data_edges.map((edge) => [edge.source, edge.target] as const),
    ...graph.control_edges.map((edge) => [edge.source, edge.target] as const),
  ];
  pairs.forEach(([source, target]) => {
    const set = downstream.get(source);
    if (!set || source === target || set.has(target)) {
      return;
    }
    set.add(target);
    indegree.set(target, (indegree.get(target) ?? 0) + 1);
  });
  const batches: string[][] = [];
  let ready = ids.filter((id) => (indegree.get(id) ?? 0) === 0);
  const placed = new Set<string>();
  while (ready.length) {
    const current = [...ready].sort();
    batches.push(current);
    current.forEach((id) => placed.add(id));
    const next = new Set<string>();
    current.forEach((id) => {
      (downstream.get(id) ?? new Set<string>()).forEach((target) => {
        const left = (indegree.get(target) ?? 0) - 1;
        indegree.set(target, left);
        if (left === 0) {
          next.add(target);
        }
      });
    });
    ready = [...next].filter((id) => !placed.has(id));
  }
  // 有环时剩余节点单独成一批，让布局仍然可读；服务端会把它判为 graph_cycle。
  const orphans = ids.filter((id) => !placed.has(id));
  if (orphans.length) {
    batches.push(orphans);
  }
  return batches;
}

/** 用服务端编译出的分批结果做自动布局：同一张图每次布局都相同。 */
export function layoutFromBatches(graph: IdeWorkflowGraph, batches: readonly string[][]): IdeWorkflowGraph {
  const placed = new Map<string, IdeWorkflowPosition>();
  batches.forEach((batch, column) => {
    batch.forEach((nodeId, row) => {
      placed.set(nodeId, {
        x: 60 + column * WORKFLOW_NODE_SPACING_X,
        y: 60 + row * WORKFLOW_NODE_SPACING_Y,
      });
    });
  });
  return {
    ...graph,
    nodes: graph.nodes.map((node) => ({ ...node, position: placed.get(node.id) ?? node.position })),
  };
}

/**
 * 布局无关的结构比较：草稿只拖动节点位置时不算「内容变了」，
 * 但保存仍会带上 position（服务端把两者分开摘要，见 semantic_checksum）。
 */
export function structureEquals(left: IdeWorkflowGraph, right: IdeWorkflowGraph): boolean {
  return JSON.stringify([
    [...left.nodes].sort((a, b) => a.id.localeCompare(b.id)).map((node) => [
      node.id, node.kind, node.label, node.gate,
      Object.entries(node.config).sort(([a], [b]) => a.localeCompare(b)),
    ]),
    [...left.data_edges].sort((a, b) => dataEdgeKey(a).localeCompare(dataEdgeKey(b))),
    [...left.control_edges].sort((a, b) => controlEdgeKey(a).localeCompare(controlEdgeKey(b))),
  ]) === JSON.stringify([
    [...right.nodes].sort((a, b) => a.id.localeCompare(b.id)).map((node) => [
      node.id, node.kind, node.label, node.gate,
      Object.entries(node.config).sort(([a], [b]) => a.localeCompare(b)),
    ]),
    [...right.data_edges].sort((a, b) => dataEdgeKey(a).localeCompare(dataEdgeKey(b))),
    [...right.control_edges].sort((a, b) => controlEdgeKey(a).localeCompare(controlEdgeKey(b))),
  ]);
}

export function graphEquals(left: IdeWorkflowGraph, right: IdeWorkflowGraph): boolean {
  return JSON.stringify([
    [...left.nodes].sort((a, b) => a.id.localeCompare(b.id)),
    [...left.data_edges].sort((a, b) => dataEdgeKey(a).localeCompare(dataEdgeKey(b))),
    [...left.control_edges].sort((a, b) => controlEdgeKey(a).localeCompare(controlEdgeKey(b))),
  ]) === JSON.stringify([
    [...right.nodes].sort((a, b) => a.id.localeCompare(b.id)),
    [...right.data_edges].sort((a, b) => dataEdgeKey(a).localeCompare(dataEdgeKey(b))),
    [...right.control_edges].sort((a, b) => controlEdgeKey(a).localeCompare(controlEdgeKey(b))),
  ]);
}

/** 从 Revision 的 top module 等上下文生成一个可交付的最小图骨架（lint→simulation）。 */
export function starterGraph(capabilities: readonly IdeWorkflowCapability[]): IdeWorkflowGraph | null {
  if (!capabilityFor(capabilities, "lint") || !capabilityFor(capabilities, "simulation")) {
    return null;
  }
  let graph = emptyGraph();
  const added: IdeWorkflowNode[] = [];
  (["lint", "simulation"] as const).forEach((kind, index) => {
    const mutation = addNode(graph, kind, capabilities, autoPosition(index));
    if (mutation.error) {
      return;
    }
    graph = mutation.graph;
    const node = graph.nodes.at(-1);
    if (node) {
      added.push(node);
    }
  });
  const [lintNode, simulationNode] = added;
  if (!lintNode || !simulationNode) {
    return null;
  }
  return { ...graph, control_edges: [{ source: lintNode.id, target: simulationNode.id, trigger: "on_success" }] };
}
