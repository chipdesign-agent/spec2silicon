/**
 * Verification Workflow 画布表面：自研 SVG 渲染，与 RTL 结构画布互不复用。
 *
 * 只负责「显示与交互」，图数据与规则一律来自 `lib/workflow/model` 与服务端 DTO；
 * 因此这里不判断能不能发布、也不把环境未就绪画成结构错误——
 * blocked（环境）与 error（结构）用两种不同描边，颜色不共享语义。
 *
 * 连接方式：点起点端口 → 点终点端口。用点击而不是 HTML5 拖拽，
 * 是因为拖拽在缩放/平移并存时命中测试不可靠，且键盘用户无法使用。
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { MouseEvent as ReactMouseEvent } from "react";

import type {
  IdeControlEdge,
  IdeDataEdge,
  IdeNodeReadiness,
  IdeWorkflowCapability,
  IdeWorkflowGraph,
  IdeWorkflowNode,
} from "../../api/ideVerification";
import { controlEdgeKey, dataEdgeKey } from "../../lib/workflow/model";

export const NODE_WIDTH = 216;
export const NODE_HEADER = 46;
export const NODE_PORT_ROW = 20;
export const NODE_PAD = 10;

export interface WorkflowSurfaceSelection {
  nodeId: string | null;
  dataKey: string | null;
  controlKey: string | null;
}

export interface WorkflowRuntimeState {
  /** 节点 ID → 该节点在选中 Run 里的阶段状态；无匹配节点时不显示。 */
  byNode: Record<string, { state: string; label: string }>;
}

interface PendingLink {
  kind: "data" | "control";
  nodeId: string;
  port: string | null;
}

interface Props {
  graph: IdeWorkflowGraph;
  capabilities: readonly IdeWorkflowCapability[];
  selection: WorkflowSurfaceSelection;
  runtime: WorkflowRuntimeState | null;
  blockedNodes: ReadonlySet<string>;
  errorNodes: ReadonlySet<string>;
  readOnly: boolean;
  onSelect: (next: WorkflowSurfaceSelection) => void;
  onMoveNode: (nodeId: string, x: number, y: number) => void;
  onLink: (kind: "data" | "control", edge: IdeDataEdge | IdeControlEdge) => void;
}

function portRows(capability: IdeWorkflowCapability | null): number {
  const inputs = capability?.inputs.length ?? 0;
  const outputs = capability?.outputs.length ?? 0;
  return Math.max(1, Math.max(inputs, outputs));
}

function nodeHeight(capability: IdeWorkflowCapability | null): number {
  return NODE_HEADER + portRows(capability) * NODE_PORT_ROW + NODE_PAD;
}

function portY(index: number): number {
  return NODE_HEADER + index * NODE_PORT_ROW + NODE_PORT_ROW / 2;
}

const READINESS_LABEL: Record<IdeNodeReadiness, string> = {
  ready: "ready",
  not_ready: "not ready",
  unknown: "unknown",
};

export function WorkflowSurface({
  graph, capabilities, selection, runtime, blockedNodes, errorNodes, readOnly,
  onSelect, onMoveNode, onLink,
}: Props) {
  const svgRef = useRef<SVGSVGElement | null>(null);
  const [viewport, setViewport] = useState({ x: 24, y: 24, scale: 1 });
  const [pending, setPending] = useState<PendingLink | null>(null);
  const drag = useRef<{ id: string; dx: number; dy: number } | null>(null);

  const byKind = useMemo(() => new Map(capabilities.map((entry) => [entry.kind, entry])), [capabilities]);
  const positions = useMemo(() => graph.nodes.map((node, index) => node.position ?? {
    x: 40 + (index % 4) * 260,
    y: 40 + Math.floor(index / 4) * 190,
  }), [graph.nodes]);

  const place = useCallback((node: IdeWorkflowNode, index: number) => {
    const position = positions[index] ?? { x: 40, y: 40 };
    return { x: position.x, y: position.y, h: nodeHeight(byKind.get(node.kind) ?? null) };
  }, [byKind, positions]);

  const nodeIndex = useMemo(() => new Map(graph.nodes.map((node, index) => [node.id, index])), [graph.nodes]);
  const nodeAt = useCallback((nodeId: string) => {
    const index = nodeIndex.get(nodeId);
    if (index === undefined) {
      return null;
    }
    const node = graph.nodes[index];
    if (!node) {
      return null;
    }
    return { node, ...place(node, index) };
  }, [graph.nodes, nodeIndex, place]);

  /** 屏幕坐标 → 画布坐标：缩放与平移都要参与，否则拖动会漂。 */
  const toCanvas = useCallback((clientX: number, clientY: number) => {
    const box = svgRef.current?.getBoundingClientRect();
    const left = box?.left ?? 0;
    const top = box?.top ?? 0;
    return { x: (clientX - left - viewport.x) / viewport.scale, y: (clientY - top - viewport.y) / viewport.scale };
  }, [viewport]);

  useEffect(() => {
    if (!drag.current) {
      return;
    }
    const move = (event: MouseEvent) => {
      const active = drag.current;
      if (!active) {
        return;
      }
      const point = toCanvas(event.clientX, event.clientY);
      onMoveNode(active.id, Math.round(point.x - active.dx), Math.round(point.y - active.dy));
    };
    const up = () => {
      drag.current = null;
    };
    window.addEventListener("mousemove", move);
    window.addEventListener("mouseup", up);
    return () => {
      window.removeEventListener("mousemove", move);
      window.removeEventListener("mouseup", up);
    };
  }, [onMoveNode, toCanvas]);

  function startDrag(event: ReactMouseEvent, node: IdeWorkflowNode, index: number) {
    // 选中在只读回放里也要发生，而且不能冒泡到 svg 的「点空白就清空」逻辑，
    // 否则看已发布版本时 Inspector 永远是空的。
    event.stopPropagation();
    onSelect({ nodeId: node.id, dataKey: null, controlKey: null });
    if (readOnly) {
      return;
    }
    const position = positions[index] ?? { x: 0, y: 0 };
    const point = toCanvas(event.clientX, event.clientY);
    drag.current = { id: node.id, dx: point.x - position.x, dy: point.y - position.y };
  }

  function clickPort(kind: "data" | "control", node: IdeWorkflowNode, port: string | null) {
    if (readOnly) {
      return;
    }
    if (!pending) {
      setPending({ kind, nodeId: node.id, port });
      return;
    }
    if (pending.kind !== kind || pending.nodeId === node.id) {
      setPending({ kind, nodeId: node.id, port });
      return;
    }
    if (kind === "data") {
      if (pending.port === null || port === null) {
        setPending(null);
        return;
      }
      onLink("data", { source: pending.nodeId, from: pending.port, target: node.id, to: port });
    } else {
      onLink("control", { source: pending.nodeId, target: node.id, trigger: "on_success" });
    }
    setPending(null);
  }

  const dataPaths = graph.data_edges.flatMap((edge) => {
    const from = nodeAt(edge.source);
    const to = nodeAt(edge.target);
    if (!from || !to) {
      return [];
    }
    const fromPorts = byKind.get(from.node.kind)?.outputs ?? [];
    const toPorts = byKind.get(to.node.kind)?.inputs ?? [];
    const fi = Math.max(0, fromPorts.findIndex((port) => port.port === edge.from));
    const ti = Math.max(0, toPorts.findIndex((port) => port.port === edge.to));
    return [{ edge, d: linkPath(from, to, fi, ti), key: dataEdgeKey(edge) }];
  });

  const controlPaths = graph.control_edges.flatMap((edge) => {
    const from = nodeAt(edge.source);
    const to = nodeAt(edge.target);
    if (!from || !to) {
      return [];
    }
    return [{ edge, d: linkPath(from, to, 0, 0, 14), key: controlEdgeKey(edge) }];
  });

  return <div className="workflow-surface">
    <div className="row wrap workflow-surface-toolbar">
      <span className="muted">Zoom {Math.round(viewport.scale * 100)}%</span>
      <button type="button" className="button" onClick={() => setViewport((v) => ({ ...v, scale: Math.min(2, v.scale + 0.15) }))} aria-label="Zoom in">+</button>
      <button type="button" className="button" onClick={() => setViewport((v) => ({ ...v, scale: Math.max(0.35, v.scale - 0.15) }))} aria-label="Zoom out">−</button>
      <button type="button" className="button" onClick={() => setViewport({ x: 24, y: 24, scale: 1 })}>Reset view</button>
      {pending ? <button type="button" className="button" onClick={() => setPending(null)}>Cancel link</button> : null}
      {pending ? <p role="status" className="muted">
        {pending.kind === "data" ? "Data link" : "Control link"} from <code>{pending.nodeId}</code>
        {pending.port ? <>.{pending.port}</> : null} — click the target port to finish.</p> : null}
    </div>
    <svg
      ref={svgRef}
      className="workflow-canvas"
      role="group"
      aria-label="Verification workflow canvas"
      onMouseDown={() => onSelect({ nodeId: null, dataKey: null, controlKey: null })}
      onWheel={(event) => {
        if (!event.ctrlKey) {
          return;
        }
        setViewport((v) => ({ ...v, scale: Math.min(2, Math.max(0.35, v.scale - Math.sign(event.deltaY) * 0.1)) }));
      }}
    >
      <defs>
        <marker id="cda-workflow-arrow" markerWidth="10" markerHeight="10" refX="8" refY="3" orient="auto">
          <path d="M0,0 L8,3 L0,6 Z" className="workflow-arrow" />
        </marker>
      </defs>
      <g transform={`translate(${viewport.x} ${viewport.y}) scale(${viewport.scale})`}>
        {dataPaths.map(({ d, key }) => <path
          key={`d-${key}`}
          d={d}
          className={`workflow-link workflow-link-data${selection.dataKey === key ? " workflow-link-selected" : ""}`}
          markerEnd="url(#cda-workflow-arrow)"
          onMouseDown={(event) => {
            event.stopPropagation();
            onSelect({ nodeId: null, dataKey: key, controlKey: null });
          }}
        />)}
        {controlPaths.map(({ d, key }) => <path
          key={`c-${key}`}
          d={d}
          className={`workflow-link workflow-link-control${selection.controlKey === key ? " workflow-link-selected" : ""}`}
          markerEnd="url(#cda-workflow-arrow)"
          onMouseDown={(event) => {
            event.stopPropagation();
            onSelect({ nodeId: null, dataKey: null, controlKey: key });
          }}
        />)}
        {graph.nodes.map((node, index) => {
          const capability = byKind.get(node.kind) ?? null;
          const box = place(node, index);
          const status = runtime?.byNode[node.id] ?? null;
          const classes = [
            "workflow-node",
            selection.nodeId === node.id ? "workflow-node-selected" : "",
            blockedNodes.has(node.id) ? "workflow-node-blocked" : "",
            errorNodes.has(node.id) ? "workflow-node-error" : "",
            node.kind === "rtl_patch" ? "workflow-node-approval" : "",
          ].filter(Boolean).join(" ");
          return <g
            key={node.id}
            transform={`translate(${box.x} ${box.y})`}
            className={classes}
            onMouseDown={(event) => startDrag(event, node, index)}
            tabIndex={0}
            role="button"
            aria-label={`${node.id} (${node.kind})`}
            onKeyDown={(event) => {
              if (event.key === "Enter" || event.key === " ") {
                event.preventDefault();
                onSelect({ nodeId: node.id, dataKey: null, controlKey: null });
              }
            }}
          >
            <rect width={NODE_WIDTH} height={box.h} rx={10} className="workflow-node-bg" />
            <text x={12} y={20} className="workflow-node-title">{node.label || node.id}</text>
            <text x={12} y={36} className="workflow-node-sub">{node.kind} · {node.gate === "all" ? "all upstream" : "any upstream"}</text>
            {capability ? <circle
              cx={NODE_WIDTH - 14}
              cy={18}
              r={5}
              className={`workflow-readiness workflow-readiness-${capability.readiness}`}
            >
              <title>{`Tooling ${READINESS_LABEL[capability.readiness]} for ${capability.display}`}</title>
            </circle> : null}
            {status ? <text x={12} y={box.h - 8} className="workflow-node-runtime">{`run: ${status.label}`}</text> : null}
            {(capability?.inputs ?? []).map((port, portIndex) => <g key={`i-${port.port}`}>
              <circle
                cx={0}
                cy={portY(portIndex)}
                r={6}
                className={`workflow-port workflow-port-in${port.required ? " workflow-port-required" : ""}${pending?.kind === "data" && pending.nodeId === node.id && pending.port === port.port ? " workflow-port-pending" : ""}`}
                onMouseDown={(event) => {
                  event.stopPropagation();
                  clickPort("data", node, port.port);
                }}
              >
                <title>{`${port.port} ← ${port.artifact_type}${port.required ? " (required)" : ""}`}</title>
              </circle>
              <text x={10} y={portY(portIndex) + 4} className="workflow-port-label">{port.port}</text>
            </g>)}
            {(capability?.outputs ?? []).map((port, portIndex) => <g key={`o-${port.port}`}>
              <circle
                cx={NODE_WIDTH}
                cy={portY(portIndex)}
                r={6}
                className={`workflow-port workflow-port-out${pending?.kind === "data" && pending.nodeId === node.id && pending.port === port.port ? " workflow-port-pending" : ""}`}
                onMouseDown={(event) => {
                  event.stopPropagation();
                  clickPort("data", node, port.port);
                }}
              >
                <title>{`${port.port} → ${port.artifact_type}`}</title>
              </circle>
              <text x={NODE_WIDTH - 10} y={portY(portIndex) + 4} className="workflow-port-label workflow-port-label-right">{port.port}</text>
            </g>)}
            <circle
              cx={NODE_WIDTH / 2}
              cy={box.h}
              r={5}
              className={`workflow-port workflow-port-control${pending?.kind === "control" && pending.nodeId === node.id ? " workflow-port-pending" : ""}`}
              onMouseDown={(event) => {
                event.stopPropagation();
                clickPort("control", node, null);
              }}
            >
              <title>Trigger link (control edge)</title>
            </circle>
          </g>;
        })}
      </g>
    </svg>
    <p className="muted workflow-surface-hint">
      Click a port to start a data link, click the bottom dot to start a trigger link. Server validation is
      authoritative: a locally drawable graph can still fail to publish.
    </p>
  </div>;
}

function linkPath(
  from: { x: number; y: number; h: number },
  to: { x: number; y: number; h: number },
  fromIndex: number,
  toIndex: number,
  dip = 0,
): string {
  const x1 = from.x + NODE_WIDTH;
  const y1 = from.y + portY(fromIndex);
  const x2 = to.x;
  const y2 = to.y + portY(toIndex);
  if (dip) {
    // 控制边从底部出发、绕到目标左侧：与数据边在视觉上分栏，避免误读为工件依赖。
    const sx = from.x + NODE_WIDTH / 2;
    const sy = from.y + from.h;
    const midY = Math.max(sy, to.y + to.h) + dip * 2;
    return `M ${sx} ${sy} C ${sx} ${midY}, ${x2 - 40} ${midY}, ${x2} ${y2}`;
  }
  const span = Math.max(40, Math.abs(x2 - x1) / 2);
  return `M ${x1} ${y1} C ${x1 + span} ${y1}, ${x2 - span} ${y2}, ${x2} ${y2}`;
}
