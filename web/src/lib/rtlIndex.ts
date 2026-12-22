export interface RtlSourceSpan {
  path: string;
  start_line: number;
  start_column: number;
  end_line: number;
  end_column: number;
}

type Bit = number | "0" | "1" | "x" | "z";
type Direction = "input" | "output" | "inout";
export interface RtlWire {
  bits: Bit[];
  offset: number;
  upto: boolean;
  source: RtlSourceSpan[];
}
export interface RtlPort extends RtlWire { direction: Direction }
export interface RtlInstance { type: string; pins: Record<string, RtlPort>; source: RtlSourceSpan[] }
export interface RtlModule {
  name: string;
  ports: Record<string, RtlPort>;
  wires: Record<string, RtlWire>;
  instances: Record<string, RtlInstance>;
  source: RtlSourceSpan[];
  blackbox: boolean;
}
export interface RtlIndex {
  schema_version: 1;
  recipe: string;
  design_id: string;
  revision_id: string;
  snapshot_hash: string;
  top: string;
  compiler: string;
  native_checksum: string;
  file_checksums: Record<string, string>;
  modules: Record<string, RtlModule>;
}
export interface RtlIndexView {
  revision_id: string;
  status: "READY" | "NOT_INDEXED" | "NOT_INSTALLED" | "UNSUPPORTED" | "TIMEOUT" | "TOO_LARGE" | "OOM";
  artifact: { version: number; checksum: string; size_bytes: number } | null;
  index: RtlIndex | null;
}

export function rtlRevisionHref(root: string, designId: string, revision: string): string {
  return `${root}/designs/${encodeURIComponent(designId)}/canvas/rtl/${encodeURIComponent(revision)}`;
}

export function own<T>(record: Record<string, T>, key: string): T | undefined {
  return Object.hasOwn(record, key) ? record[key] : undefined;
}

export function moduleAt(index: RtlIndex, path: readonly string[]): RtlModule | undefined {
  let result = own(index.modules, index.top);
  for (const name of path) {
    const instance = result && !result.blackbox ? own(result.instances, name) : undefined;
    result = instance ? own(index.modules, instance.type) : undefined;
  }
  return result;
}

export function bitNumber(wire: RtlWire, position: number): number {
  return wire.offset + (wire.upto ? wire.bits.length - 1 - position : position);
}

export function rtlPortLabel(name: string, wire: RtlWire): string {
  const width = wire.bits.length;
  if (width <= 1 && wire.offset === 0) return name;
  const first = bitNumber(wire, width - 1);
  const last = bitNumber(wire, 0);
  return name + (first === last ? `[${first}]` : `[${first}:${last}]`);
}

export function formatBitRanges(bits: readonly number[]): string {
  const sorted = [...new Set(bits)].sort((a, b) => b - a);
  const ranges: string[] = [];
  for (let start = 0; start < sorted.length;) {
    let end = start;
    while (end + 1 < sorted.length && sorted[end + 1] === sorted[end]! - 1) end++;
    ranges.push(start === end ? String(sorted[start]) : `${sorted[start]}:${sorted[end]}`);
    start = end + 1;
  }
  return ranges.length ? `[${ranges.join(", ")}]` : "";
}

type Link =
  | { kind: "boundary"; port: string; position: number }
  | { kind: "pin"; instance: string; port: string; position: number };

const moduleLinks = new WeakMap<RtlModule, Map<number, Link[]>>();
function connections(module: RtlModule): Map<number, Link[]> {
  const existing = moduleLinks.get(module);
  if (existing) return existing;
  const links = new Map<number, Link[]>();
  function connect(bits: Bit[], make: (position: number) => Link) {
    bits.forEach((bit, position) => {
      if (typeof bit !== "number") return;
      let group = links.get(bit);
      if (!group) { group = []; links.set(bit, group); }
      group.push(make(position));
    });
  }
  for (const [port, wire] of Object.entries(module.ports)) {
    connect(wire.bits, position => ({ kind: "boundary", port, position }));
  }
  for (const [instance, cell] of Object.entries(module.instances)) {
    for (const [port, pin] of Object.entries(cell.pins)) {
      connect(pin.bits, position => ({ kind: "pin", instance, port, position }));
    }
  }
  moduleLinks.set(module, links);
  return links;
}

export interface RtlTraceHit {
  scope: string[];
  port: string;
  direction: Direction;
  bits: number[];
  terminal: boolean;
  source: RtlSourceSpan[];
}

export function traceSignal(index: RtlIndex, path: string[], selection: RtlWire, lane: number | null) {
  const bits = lane === null ? selection.bits : selection.bits.filter((_, pos) => bitNumber(selection, pos) === lane);
  const constants = [...new Set(bits.filter((bit): bit is Exclude<Bit, number> => typeof bit === "string"))];
  const queue: { path: string[]; bit: number }[] = [];
  const visited = new Set<string>();
  const hits = new Map<string, RtlTraceHit>();
  let truncated = false;
  function visit(scope: string[], bit: Bit | undefined) {
    if (typeof bit !== "number") return;
    const key = JSON.stringify([scope, bit]);
    if (visited.has(key)) return;
    if (visited.size >= 12_000 || scope.length > 64) { truncated = true; return; }
    visited.add(key);
    queue.push({ path: scope, bit });
  }
  function record(scope: string[], port: string, pin: RtlPort, position: number,
                  terminal: boolean, source: RtlSourceSpan[]) {
    const key = JSON.stringify([scope, port]);
    let hit = hits.get(key);
    if (!hit) {
      if (hits.size >= 250) { truncated = true; return; }
      hit = { scope, port, direction: pin.direction, bits: [], terminal, source };
      hits.set(key, hit);
    }
    const bit = bitNumber(pin, position);
    if (!hit.bits.includes(bit)) hit.bits.push(bit);
  }

  for (const bit of bits) visit(path, bit);
  for (const current of queue) {
    const mod = moduleAt(index, current.path);
    if (!mod) continue;
    for (const link of connections(mod).get(current.bit) ?? []) {
      if (link.kind === "boundary") {
        const port = mod.ports[link.port]!;
        record(current.path, link.port, port, link.position, false, port.source);
        if (current.path.length > 0) {
          const parentPath = current.path.slice(0, -1);
          const parent = moduleAt(index, parentPath);
          const instance = parent && own(parent.instances, current.path.at(-1)!);
          visit(parentPath, (instance && own(instance.pins, link.port))?.bits[link.position]);
        }
        continue;
      }
      const instance = mod.instances[link.instance]!;
      const next = [...current.path, link.instance];
      const child = own(index.modules, instance.type);
      const port = child && own(child.ports, link.port);
      if (child && port && !child.blackbox) {
        visit(next, port.bits[link.position]);
      } else {
        const pin = instance.pins[link.port]!;
        record(next, link.port, port ?? pin, link.position, true, port?.source.length ? port.source : instance.source);
      }
    }
  }
  return { hits: [...hits.values()], constants, truncated };
}

export interface SourceMatch {
  scope: string[];
  name: string;
  kind: "module" | "signal" | "instance";
  span: RtlSourceSpan;
}

export function matchSource(index: RtlIndex, file: string, line: number) {
  const matches: SourceMatch[] = [];
  const pending: string[][] = [[]];
  const local = new WeakMap<RtlModule, Omit<SourceMatch, "scope">[]>();
  let truncated = false;
  for (const scope of pending) {
    const mod = moduleAt(index, scope);
    if (!mod) continue;
    let candidates = local.get(mod);
    if (!candidates) {
      const match = (kind: SourceMatch["kind"], name: string, spans: RtlSourceSpan[]) => spans
        .filter(span => span.path === file && span.start_line <= line && line <= span.end_line)
        .map(span => ({ kind, name, span }));
      candidates = [
        ...Object.entries(mod.ports).flatMap(([name, port]) => match("signal", name, port.source)),
        ...Object.entries(mod.wires).flatMap(([name, wire]) => match("signal", name, wire.source)),
        ...Object.entries(mod.instances).flatMap(([name, cell]) => match("instance", name, cell.source)),
      ];
      if (candidates.length === 0) candidates = match("module", mod.name, mod.source);
      local.set(mod, candidates);
    }
    for (const candidate of candidates) {
      if (matches.length >= 250) { truncated = true; break; }
      matches.push({ ...candidate, scope });
    }
    if (scope.length >= 64 || pending.length >= 6000) { truncated = true; continue; }
    for (const [name, cell] of Object.entries(mod.instances)) {
      const child = own(index.modules, cell.type);
      if (!child || child.blackbox) continue;
      if (pending.length >= 6000) { truncated = true; break; }
      pending.push([...scope, name]);
    }
  }
  const exact = matches.filter(match => match.kind !== "module");
  return { matches: exact.length > 0 ? exact : matches, truncated };
}
