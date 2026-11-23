/**
 * 可编辑框图画布：模块块、端口、连线都在这里画；拖拽只改坐标，不触发任何执行。
 *
 * 交互契约：
 * - 点模块 → 选中（右侧属性面板）；
 * - 点端口 → 先点输出、再点输入建立连线；不合法的连线由页面用 connect() 拒绝；
 * - 拖模块 → 只改 x/y，坐标四舍五入后写回图；
 * - 连线只读展示位宽；宽不匹配等由本地检查面板报出，画布不偷偷"修正"。
 */
import type { PointerEvent as ReactPointerEvent } from "react";
import { useRef } from "react";

import {
  findModule,
  findPort,
  moduleHeight,
  portPoint,
  type DesignGraph,
  type DesignModule,
} from "../../lib/rtlDesign";

const MODULE_WIDTH = 190;
const VIEW_WIDTH = 1200;
const VIEW_HEIGHT = 820;

export interface PortRef {
  module: string;
  port: string;
}

interface DesignerCanvasProps {
  graph: DesignGraph;
  selectedId: string | null;
  selectedNetId: string | null;
  pending: PortRef | null;
  onSelectModule: (id: string | null) => void;
  onSelectNet: (id: string | null) => void;
  onPortClick: (ref: PortRef) => void;
  onMove: (id: string, x: number, y: number) => void;
}

interface DragState {
  id: string;
  offsetX: number;
  offsetY: number;
}

function toCanvasPoint(svg: SVGSVGElement, event: { clientX: number; clientY: number }) {
  const rect = svg.getBoundingClientRect();
  const scaleX = rect.width > 0 ? VIEW_WIDTH / rect.width : 1;
  const scaleY = rect.height > 0 ? VIEW_HEIGHT / rect.height : 1;
  return {
    x: (event.clientX - rect.left) * scaleX,
    y: (event.clientY - rect.top) * scaleY,
  };
}

function netPath(graph: DesignGraph, netId: string): string | null {
  const net = graph.nets.find((item) => item.id === netId);
  if (!net) {
    return null;
  }
  const source = findModule(graph, net.from_module);
  const target = findModule(graph, net.to_module);
  const sourcePort = source === null ? null : findPort(source, net.from_port);
  const targetPort = target === null ? null : findPort(target, net.to_port);
  if (source === null || target === null || sourcePort === null || targetPort === null) {
    return null;
  }
  const from = portPoint(source, sourcePort, MODULE_WIDTH);
  const to = portPoint(target, targetPort, MODULE_WIDTH);
  const bend = Math.max(30, Math.abs(to.x - from.x) / 2);
  return `M ${from.x} ${from.y} C ${from.x + bend} ${from.y}, ${to.x - bend} ${to.y}, ${to.x} ${to.y}`;
}

function portLabelOffset(module: DesignModule, index: number) {
  return { y: module.y + 42 + index * 20 };
}

export function DesignerCanvas({
  graph,
  selectedId,
  selectedNetId,
  pending,
  onSelectModule,
  onSelectNet,
  onPortClick,
  onMove,
}: DesignerCanvasProps) {
  const drag = useRef<DragState | null>(null);

  const handlePointerDown = (
    event: ReactPointerEvent<SVGGElement>,
    module: DesignModule,
  ) => {
    if (event.button !== 0) {
      return;
    }
    const svg = event.currentTarget.ownerSVGElement;
    if (svg === null) {
      return;
    }
    const point = toCanvasPoint(svg, event);
    drag.current = {
      id: module.id,
      offsetX: point.x - module.x,
      offsetY: point.y - module.y,
    };
    event.currentTarget.setPointerCapture?.(event.pointerId);
    onSelectModule(module.id);
    onSelectNet(null);
  };

  const handlePointerMove = (event: ReactPointerEvent<SVGSVGElement>) => {
    const state = drag.current;
    if (state === null) {
      return;
    }
    const point = toCanvasPoint(event.currentTarget, event);
    onMove(state.id, point.x - state.offsetX, point.y - state.offsetY);
  };

  const stopDrag = () => {
    drag.current = null;
  };

  return (
    <div className="designer-canvas-wrap">
      <svg
        className="designer-canvas"
        viewBox={`0 0 ${VIEW_WIDTH} ${VIEW_HEIGHT}`}
        role="img"
        aria-label="RTL block diagram"
        onPointerMove={handlePointerMove}
        onPointerUp={stopDrag}
        onPointerLeave={stopDrag}
        onClick={() => {
          onSelectNet(null);
          onSelectModule(null);
        }}
      >
        <defs>
          <marker
            id="designer-arrow"
            viewBox="0 0 10 10"
            refX="9"
            refY="5"
            markerWidth="7"
            markerHeight="7"
            orient="auto-start-reverse"
          >
            <path d="M 0 0 L 10 5 L 0 10 z" className="designer-arrow" />
          </marker>
        </defs>

        <g className="designer-nets">
          {graph.nets.map((net) => {
            const path = netPath(graph, net.id);
            if (path === null) {
              return null;
            }
            const selected = net.id === selectedNetId;
            return (
              <g key={net.id}>
                <path
                  d={path}
                  className="designer-net-hit"
                  onClick={(event) => {
                    event.stopPropagation();
                    onSelectNet(net.id);
                  }}
                />
                <path
                  d={path}
                  markerEnd="url(#designer-arrow)"
                  className={selected ? "designer-net designer-net-selected" : "designer-net"}
                />
              </g>
            );
          })}
        </g>

        <g className="designer-modules">
          {graph.modules.map((module) => {
            const selected = module.id === selectedId;
            const height = moduleHeight(module);
            return (
              <g
                key={module.id}
                className={selected ? "designer-module designer-module-selected" : "designer-module"}
                onPointerDown={(event) => handlePointerDown(event, module)}
                onClick={(event) => {
                  event.stopPropagation();
                  onSelectModule(module.id);
                  onSelectNet(null);
                }}
                data-module-id={module.id}
              >
                <rect
                  x={module.x}
                  y={module.y}
                  width={MODULE_WIDTH}
                  height={height}
                  rx={10}
                  className="designer-module-box"
                />
                <text x={module.x + 12} y={module.y + 20} className="designer-module-name">
                  {module.name}
                </text>
                <text x={module.x + 12} y={module.y + 34} className="designer-module-kind">
                  {module.kind}
                  {module.kind === "memory" || module.kind === "fifo"
                    ? ` · depth ${module.depth ?? 0}`
                    : ""}
                  {` · [${module.width}]`}
                </text>
                {module.ports.map((port, index) => {
                  const point = portPoint(module, port, MODULE_WIDTH);
                  const isPending =
                    pending !== null
                    && pending.module === module.id
                    && pending.port === port.id;
                  const left = { y: portLabelOffset(module, index).y };
                  return (
                    <g key={port.id}>
                      <circle
                        cx={point.x}
                        cy={point.y}
                        r={6}
                        className={
                          isPending
                            ? "designer-port designer-port-pending"
                            : `designer-port designer-port-${port.direction}`
                        }
                        onClick={(event) => {
                          event.stopPropagation();
                          onPortClick({ module: module.id, port: port.id });
                        }}
                        data-port-id={port.id}
                        data-port-direction={port.direction}
                      />
                      <text
                        x={port.direction === "output" ? module.x + MODULE_WIDTH - 12 : module.x + 12}
                        y={left.y + 4}
                        textAnchor={port.direction === "output" ? "end" : "start"}
                        className="designer-port-label"
                      >
                        {port.name} [{port.width}]
                      </text>
                    </g>
                  );
                })}
              </g>
            );
          })}
        </g>
      </svg>
      {pending !== null ? (
        <p className="designer-hint">
          Wiring from <span className="mono">{pending.module}.{pending.port}</span> — click an input
          port to finish, or press Escape / Cancel to stop.
        </p>
      ) : (
        <p className="designer-hint muted">
          Drag blocks to move them. Click an output port, then an input port, to wire them.
        </p>
      )}
    </div>
  );
}
