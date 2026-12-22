import { bitNumber, formatBitRanges, own, rtlPortLabel, type RtlIndex, type RtlModule, type RtlPort, type RtlSourceSpan } from "../rtlIndex";
import { emptyDoc } from "./doc";
import { layeredLayout } from "./layout";
import type { CanvasBlock, CanvasDoc, PortRef } from "./types";

const MAX_SCOPE_INSTANCES = 160;
const MAX_SCOPE_CONNECTIONS = 1500;

export interface RevisionGraphNode {
  instance?: string;
  type: string;
  canEnter: boolean;
  source: RtlSourceSpan[];
}

interface Endpoint extends PortRef {
  pin: RtlPort;
  declaration: RtlPort;
  name: string;
  role: "driver" | "load" | "inout";
}

interface Connection {
  driver: Endpoint;
  load: Endpoint;
  lanes: { bit: number; from: number; to: number }[];
}

export interface RevisionGraph {
  doc: CanvasDoc;
  nodes: Map<string, RevisionGraphNode>;
  ports: Map<string, Endpoint[]>;
  connections: Map<string, Connection>;
  hiddenInstances: number;
  truncated: boolean;
}

function operationKind(type: string): CanvasBlock["kind"] {
  if (/^\$(?:[as]?dff|dffe|adffe|sdffe|sdffce|dffsr|ff|[a]?dlatch)$/.test(type)) return "register";
  if (/^\$(?:p|b|bwm)?mux$/.test(type)) return "mux";
  if (/^\$mem(?:_|$)/.test(type)) return "memory";
  if (/^\$(?:add|sub|mul|div|mod|lt|le|gt|ge|eq|ne)$/.test(type)) return "alu";
  return "logic";
}

/** Build one scope at a time. This document is never an editable structure draft. */
export function revisionGraph(index: RtlIndex, module: RtlModule, includeCells: boolean, focusedInstance?: string): RevisionGraph {
  const doc = emptyDoc(index.design_id);
  const nodes = new Map<string, RevisionGraphNode>();
  const portsByBlock = new Map<string, Endpoint[]>();
  const connections = new Map<string, Connection>();
  const endpoints: Endpoint[] = [];
  const instances = Object.entries(module.instances);
  const shown = instances.filter(([, cell]) => includeCells || own(index.modules, cell.type));
  const visibleInstances = shown.slice(0, MAX_SCOPE_INSTANCES);
  const focused = focusedInstance ? shown.find(([name]) => name === focusedInstance) : undefined;
  if (focused && !visibleInstances.includes(focused)) visibleInstances[MAX_SCOPE_INSTANCES - 1] = focused;

  function addBlock(name: string, node: RevisionGraphNode, pins: [string, RtlPort][],
                    kind: CanvasBlock["kind"], declarations: RtlModule["ports"], boundary?: RtlPort["direction"]) {
    if (pins.length === 0 && boundary) return;
    const id = `m${doc.block_order.length + 1}`;
    const blockEndpoints: Endpoint[] = [];
    const ports = pins.map(([pinName, pin], i) => {
      const port = `p${i + 1}`;
      const direction = boundary
        ? boundary === "output" ? "input" : "output"
        : pin.direction === "output" ? "output" : "input";
      const declaration = own(declarations, pinName) ?? pin;
      blockEndpoints.push({ block: id, port, pin, declaration, name: pinName,
        role: pin.direction === "inout" ? "inout" : direction === "output" ? "driver" : "load" });
      return { id: port, name: pinName, direction, width: pin.bits.length,
        rtl: { label: rtlPortLabel(pinName, declaration), direction: pin.direction } } as const;
    });
    endpoints.push(...blockEndpoints);
    portsByBlock.set(id, blockEndpoints);
    const block: CanvasBlock = {
      id, name, ports, kind,
      parent_id: null, x: 0, y: 0, width: Math.max(1, ...ports.map(port => port.width)),
      note: node.type, collapsed: false,
      ...(boundary ? { io_direction: boundary === "output" ? "output" : "input" } : {}),
    };
    doc.blocks[id] = block;
    doc.block_order.push(id);
    nodes.set(id, node);
  }

  for (const direction of ["input", "inout", "output"] as const) {
    const label = { input: "Inputs", output: "Outputs", inout: "Bidirectional ports" }[direction];
    addBlock(label, { type: module.name, canEnter: false, source: module.source },
      Object.entries(module.ports).filter(([, pin]) => pin.direction === direction), "io", module.ports, direction);
  }
  for (const [name, cell] of visibleInstances) {
    const child = own(index.modules, cell.type);
    addBlock(name.startsWith("$") ? cell.type : name, {
      instance: name, type: child?.name ?? cell.type,
      canEnter: !!child && !child.blackbox, source: cell.source,
    }, Object.entries(cell.pins), child ? "logic" : operationKind(cell.type), child?.ports ?? {});
  }

  // Count drivers even for hidden cells so the architecture view never invents
  // a direct connection between endpoints on an ambiguous or bidirectional bit.
  const visible = new Map(endpoints.map(endpoint => [endpoint.pin, endpoint]));
  const drivers = new Map<number, { endpoint: Endpoint; position: number } | null>();
  function registerDriver(pin: RtlPort) {
    const endpoint = pin.direction === "inout" ? null : visible.get(pin) ?? null;
    for (const [position, bit] of pin.bits.entries()) {
      if (typeof bit !== "number") continue;
      const previous = drivers.get(bit);
      drivers.set(bit, previous === undefined && endpoint ? { endpoint, position } : null);
    }
  }
  for (const port of Object.values(module.ports)) if (port.direction !== "output") registerDriver(port);
  for (const [, instance] of instances) {
    for (const pin of Object.values(instance.pins)) if (pin.direction !== "input") registerDriver(pin);
  }

  // A drawn connection means these endpoints share one or more actual RTL bits.
  // Repeated lanes of a bus between the same port pair produce one edge.
  let truncated = shown.length > MAX_SCOPE_INSTANCES;
  loads: for (const load of endpoints) {
    if (load.role !== "load") continue;
    const sources = new Map<Endpoint, Connection["lanes"]>();
    for (const [to, bit] of load.pin.bits.entries()) {
      if (typeof bit !== "number") continue;
      const driver = drivers.get(bit);
      if (!driver || driver.endpoint.block === load.block) continue;
      const lanes = sources.get(driver.endpoint) ?? [];
      lanes.push({ bit, from: bitNumber(driver.endpoint.declaration, driver.position), to: bitNumber(load.declaration, to) });
      sources.set(driver.endpoint, lanes);
    }
    for (const [driver, lanes] of sources) {
      if (doc.net_order.length >= MAX_SCOPE_CONNECTIONS) {
        truncated = true;
        break loads;
      }
      const id = `n${doc.net_order.length + 1}`;
      const fromBits = [...new Set(lanes.map(lane => lane.from))];
      const bits = [...new Set(lanes.map(lane => lane.bit))];
      const width = bits.length;
      const label = width === driver.pin.bits.length ? rtlPortLabel(driver.name, driver.declaration)
        : driver.name + formatBitRanges(fromBits);
      connections.set(id, { driver, load, lanes });
      doc.net_order.push(id);
      doc.nets[id] = {
        id, scope_id: null,
        from: { block: driver.block, port: driver.port }, to: { block: load.block, port: load.port }, rtl: { label, width, bits },
      };
    }
  }
  const { positions } = layeredLayout(doc, null, { columnGap: 180, rowGap: 28 });
  for (const block of Object.values(doc.blocks)) Object.assign(block, positions[block.id]);
  return { doc, nodes, ports: portsByBlock, connections, hiddenInstances: instances.length - shown.length, truncated };
}
