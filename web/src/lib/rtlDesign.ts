/**
 * 手绘 RTL 框图的数据模型（用户画的结构就是权威来源）。
 *
 * 与 run 的归档报告完全解耦：
 * - 这里没有 netlist 解析，也不推断流水线结论；用户放的模块和连线就是这张图的全部事实；
 * - 本地规则检查只报"能从图上直接算出来的问题"（宽不匹配、未驱动、重复名等），
 *   不冒充仿真/综合结论；AI 建议另有入口，未配置模型时明确不可用。
 * - 持久化只写 localStorage；图不存在服务端，也不进入任何 run 的证据链。
 */

export const DESIGN_SCHEMA_VERSION = 1 as const;

export const MAX_MODULES = 64;
export const MAX_PORTS_PER_MODULE = 24;
export const MAX_NETS = 256;
export const MAX_NAME_CHARS = 40;
export const MAX_WIDTH_BITS = 1024;
export const MAX_DEPTH = 65536;

export type ModuleKind =
  | "io"
  | "register"
  | "mux"
  | "fifo"
  | "alu"
  | "logic"
  | "counter"
  | "memory";

export type PortDirection = "input" | "output";

export interface DesignPort {
  id: string;
  name: string;
  direction: PortDirection;
  width: number;
}

export interface DesignModule {
  id: string;
  name: string;
  kind: ModuleKind;
  x: number;
  y: number;
  /** 数据位宽（展示与检查用）；端口各自还有自己的位宽。 */
  width: number;
  depth?: number;
  /** 仅 io 块使用：这个是顶层输入还是顶层输出。 */
  io_direction?: PortDirection;
  ports: DesignPort[];
  note?: string;
}

export interface DesignNet {
  id: string;
  from_module: string;
  from_port: string;
  to_module: string;
  to_port: string;
}

export interface DesignGraph {
  schema: 1;
  design: string;
  modules: DesignModule[];
  nets: DesignNet[];
}

export type IssueSeverity = "error" | "warning" | "info";

export interface DesignIssue {
  id: string;
  severity: IssueSeverity;
  message: string;
  module_id: string | null;
}

export interface LibraryEntry {
  kind: Exclude<ModuleKind, "io">;
  label: string;
  description: string;
}

export const MODULE_LIBRARY: readonly LibraryEntry[] = [
  { kind: "register", label: "Register", description: "d → q, clocked" },
  { kind: "counter", label: "Counter", description: "increment / decrement, clocked" },
  { kind: "mux", label: "Mux", description: "a / b selected by sel" },
  { kind: "alu", label: "ALU", description: "a / b with op code" },
  { kind: "logic", label: "Logic", description: "combinational block" },
  { kind: "fifo", label: "FIFO", description: "write / read with full and empty" },
  { kind: "memory", label: "Memory", description: "addressed storage array" },
];

export function clampWidth(width: number): number {
  if (!Number.isFinite(width)) {
    return 1;
  }
  return Math.min(MAX_WIDTH_BITS, Math.max(1, Math.trunc(width)));
}

/** 深度为 2 的幂时地址位是 log2；其他深度向上取整，不假装恰好装得下。 */
export function addressBits(depth: number): number {
  const clamped = Math.min(MAX_DEPTH, Math.max(1, Math.trunc(depth)));
  return Math.max(1, Math.ceil(Math.log2(clamped)));
}

type PortTemplate = readonly [string, PortDirection, number];

function templatePorts(
  kind: Exclude<ModuleKind, "io">,
  dataWidth: number,
  depth: number,
): readonly PortTemplate[] {
  const w = clampWidth(dataWidth);
  const addr = addressBits(depth);
  switch (kind) {
    case "register":
      return [
        ["d", "input", w],
        ["clk", "input", 1],
        ["rst", "input", 1],
        ["q", "output", w],
      ];
    case "counter":
      return [
        ["inc", "input", 1],
        ["dec", "input", 1],
        ["clk", "input", 1],
        ["rst", "input", 1],
        ["q", "output", w],
      ];
    case "mux":
      return [
        ["a", "input", w],
        ["b", "input", w],
        ["sel", "input", 1],
        ["y", "output", w],
      ];
    case "alu":
      return [
        ["a", "input", w],
        ["b", "input", w],
        ["op", "input", 4],
        ["y", "output", w],
        ["zero", "output", 1],
      ];
    case "logic":
      return [
        ["a", "input", w],
        ["b", "input", w],
        ["y", "output", w],
      ];
    case "fifo":
      return [
        ["din", "input", w],
        ["wr_en", "input", 1],
        ["rd_en", "input", 1],
        ["clk", "input", 1],
        ["rst", "input", 1],
        ["dout", "output", w],
        ["full", "output", 1],
        ["empty", "output", 1],
      ];
    case "memory":
      return [
        ["we", "input", 1],
        ["waddr", "input", addr],
        ["wdata", "input", w],
        ["re", "input", 1],
        ["raddr", "input", addr],
        ["clk", "input", 1],
        ["rdata", "output", w],
      ];
  }
}

function portsFor(
  kind: Exclude<ModuleKind, "io">,
  dataWidth: number,
  depth: number,
  idsFrom: number,
): DesignPort[] {
  return templatePorts(kind, dataWidth, depth).map(([name, direction, width], index) => ({
    id: `p${idsFrom + index}`,
    name,
    direction,
    width,
  }));
}

let idCursor = 0;

/** 可预测的模块 id；测试与持久化都依赖它稳定。 */
export function nextModuleId(): string {
  idCursor += 1;
  return `m${idCursor}`;
}

/** 组件层重建图时把游标推到已用最大值之后，避免新模块撞 id。 */
export function syncIdCursor(graph: DesignGraph): void {
  for (const module of graph.modules) {
    const match = /^m(\d+)$/.exec(module.id);
    if (match) {
      idCursor = Math.max(idCursor, Number(match[1]));
    }
  }
}

export function nextPortId(module: DesignModule): string {
  let max = 0;
  for (const port of module.ports) {
    const match = /^p(\d+)$/.exec(port.id);
    if (match) {
      max = Math.max(max, Number(match[1]));
    }
  }
  return `p${max + 1}`;
}

export function nextNetId(graph: DesignGraph): string {
  let max = 0;
  for (const net of graph.nets) {
    const match = /^n(\d+)$/.exec(net.id);
    if (match) {
      max = Math.max(max, Number(match[1]));
    }
  }
  return `n${max + 1}`;
}

export function emptyDesign(design: string): DesignGraph {
  return { schema: DESIGN_SCHEMA_VERSION, design, modules: [], nets: [] };
}

export interface CreateModuleOptions {
  width?: number;
  depth?: number;
  ioDirection?: PortDirection;
  note?: string;
  id?: string;
}

function modulePortStart(_moduleId: string): number {
  // 端口 id 只需在同一模块内唯一，因此每个模块都从 p1 开始，读图/测试都好认。
  return 1;
}

export function createModule(
  kind: ModuleKind,
  name: string,
  at: { x: number; y: number },
  options: CreateModuleOptions = {},
): DesignModule {
  const id = options.id ?? nextModuleId();
  const dataWidth = clampWidth(options.width ?? 8);
  const depth = Math.min(MAX_DEPTH, Math.max(1, Math.trunc(options.depth ?? 16)));
  const base = modulePortStart(id);
  if (kind === "io") {
    const direction = options.ioDirection ?? "input";
    return {
      id,
      name,
      kind,
      x: Math.max(0, at.x),
      y: Math.max(0, at.y),
      width: dataWidth,
      io_direction: direction,
      // 顶层输入引脚是源（output），顶层输出引脚是汇（input）。
      ports: [
        {
          id: `p${base}`,
          name,
          direction: direction === "input" ? "output" : "input",
          width: dataWidth,
        },
      ],
    };
  }
  return {
    id,
    name,
    kind,
    x: Math.max(0, at.x),
    y: Math.max(0, at.y),
    width: dataWidth,
    depth: kind === "memory" || kind === "fifo" ? depth : undefined,
    ports: portsFor(kind, dataWidth, depth, base),
    note: options.note,
  };
}

export function moduleHeight(module: DesignModule): number {
  return Math.max(64, 48 + module.ports.length * 20);
}

export function portPoint(
  module: DesignModule,
  port: DesignPort,
  moduleWidth = 190,
): { x: number; y: number } {
  const index = module.ports.findIndex((item) => item.id === port.id);
  const y = module.y + 42 + Math.max(0, index) * 20;
  return { x: port.direction === "output" ? module.x + moduleWidth : module.x, y };
}

// ------------------------------------------------------------------ FIFO 模板

function ioPin(
  id: string,
  name: string,
  direction: PortDirection,
  x: number,
  y: number,
  width: number,
): DesignModule {
  return createModule("io", name, { x, y }, { id, width, ioDirection: direction });
}

function starterModule(
  id: string,
  kind: Exclude<ModuleKind, "io">,
  name: string,
  x: number,
  y: number,
  width: number,
  note: string,
  depth?: number,
): DesignModule {
  return createModule(kind, name, { x, y }, { id, width, depth, note });
}

/** 模板块的端口是定制的（例如 5 位比较、4 位加一），不套用通用引脚表。 */
function customModule(
  id: string,
  kind: ModuleKind,
  name: string,
  x: number,
  y: number,
  width: number,
  ports: ReadonlyArray<readonly [string, PortDirection, number]>,
  note: string,
): DesignModule {
  return {
    id,
    name,
    kind,
    x,
    y,
    width,
    ports: ports.map(([portName, direction, portWidth], index) => ({
      id: `p${index + 1}`,
      name: portName,
      direction,
      width: portWidth,
    })),
    note,
  };
}

function link(
  id: string,
  fromModule: string,
  fromPort: string,
  toModule: string,
  toPort: string,
): DesignNet {
  return {
    id,
    from_module: fromModule,
    from_port: fromPort,
    to_module: toModule,
    to_port: toPort,
  };
}

/**
 * FIFO 起始框图：存储阵列、读/写指针、计数与空满比较、输出寄存器。
 *
 * 这是"模板草稿"，不是模型生成，也不是从本次 run 的 netlist 解析出来的；
 * 用户可以在画布上改。同步复位、写满忽略、读空忽略等语义以 Specification 为准。
 */
export function fifoStarterDesign(): DesignGraph {
  const modules: DesignModule[] = [
    ioPin("io_clk", "clk", "input", 20, 30, 1),
    ioPin("io_rst", "rst", "input", 20, 120, 1),
    ioPin("io_din", "din", "input", 20, 210, 8),
    ioPin("io_wr_en", "wr_en", "input", 20, 300, 1),
    ioPin("io_rd_en", "rd_en", "input", 20, 390, 1),
    ioPin("io_dout", "dout", "output", 1000, 210, 8),
    ioPin("io_full", "full", "output", 1000, 400, 1),
    ioPin("io_empty", "empty", "output", 1000, 470, 1),
    starterModule("mem", "memory", "storage_array", 280, 200, 8, "DEPTH entries of DATA_WIDTH", 16),
    starterModule("wr_ptr", "register", "write_ptr", 540, 40, 4, "wraps at DEPTH"),
    starterModule("rd_ptr", "register", "read_ptr", 540, 240, 4, "wraps at DEPTH"),
    starterModule("count", "counter", "count", 540, 470, 5, "0..DEPTH"),
    customModule("wr_next", "logic", "write_ptr_next", 540, 140, 4,
      [["a", "input", 4], ["en", "input", 1], ["y", "output", 4]], "pointer + 1 when accepted"),
    customModule("rd_next", "logic", "read_ptr_next", 540, 340, 4,
      [["a", "input", 4], ["en", "input", 1], ["y", "output", 4]], "pointer + 1 when accepted"),
    customModule("full_logic", "logic", "full_logic", 800, 100, 5,
      [["a", "input", 5], ["y", "output", 1]], "full = count == DEPTH"),
    customModule("empty_logic", "logic", "empty_logic", 800, 300, 5,
      [["a", "input", 5], ["y", "output", 1]], "empty = count == 0"),
    starterModule("dout_reg", "register", "dout_reg", 800, 480, 8, "non-FWFT output register"),
  ];

  const nets: DesignNet[] = [
    link("n1", "io_clk", "p1", "wr_ptr", "p2"),
    link("n2", "io_clk", "p1", "rd_ptr", "p2"),
    link("n3", "io_clk", "p1", "count", "p3"),
    link("n4", "io_clk", "p1", "dout_reg", "p2"),
    link("n5", "io_rst", "p1", "wr_ptr", "p3"),
    link("n6", "io_rst", "p1", "rd_ptr", "p3"),
    link("n7", "io_rst", "p1", "count", "p4"),
    link("n8", "io_rst", "p1", "dout_reg", "p3"),
    link("n9", "io_din", "p1", "mem", "p3"),
    link("n10", "io_wr_en", "p1", "mem", "p1"),
    link("n12", "io_wr_en", "p1", "count", "p1"),
    link("n13", "io_rd_en", "p1", "mem", "p4"),
    link("n15", "io_rd_en", "p1", "count", "p2"),
    link("n16", "wr_ptr", "p4", "mem", "p2"),
    link("n17", "rd_ptr", "p4", "mem", "p5"),
    link("n18", "mem", "p7", "dout_reg", "p1"),
    link("n19", "count", "p5", "full_logic", "p1"),
    link("n20", "count", "p5", "empty_logic", "p1"),
    link("n21", "full_logic", "p2", "io_full", "p1"),
    link("n22", "empty_logic", "p2", "io_empty", "p1"),
    link("n23", "dout_reg", "p4", "io_dout", "p1"),
    link("n24", "wr_ptr", "p4", "wr_next", "p1"),
    link("n25", "io_wr_en", "p1", "wr_next", "p2"),
    link("n26", "wr_next", "p3", "wr_ptr", "p1"),
    link("n27", "rd_ptr", "p4", "rd_next", "p1"),
    link("n28", "io_rd_en", "p1", "rd_next", "p2"),
    link("n29", "rd_next", "p3", "rd_ptr", "p1"),
    link("n30", "io_clk", "p1", "mem", "p6"),
  ];

  return { schema: DESIGN_SCHEMA_VERSION, design: "fifo", modules, nets };
}

/** 起始草稿：目前只有 FIFO 有固定模板；其他设计从空图开始，不编造结构。 */
export function draftForDesign(design: string): DesignGraph {
  if (design === "fifo") {
    return fifoStarterDesign();
  }
  return emptyDesign(design);
}

// --------------------------------------------------------------------- 编辑

export function findModule(graph: DesignGraph, moduleId: string): DesignModule | null {
  return graph.modules.find((module) => module.id === moduleId) ?? null;
}

export function findPort(module: DesignModule, portId: string): DesignPort | null {
  return module.ports.find((port) => port.id === portId) ?? null;
}

export function moveModule(
  graph: DesignGraph,
  moduleId: string,
  x: number,
  y: number,
): DesignGraph {
  const nx = Math.max(0, Math.round(x));
  const ny = Math.max(0, Math.round(y));
  return {
    ...graph,
    modules: graph.modules.map((module) =>
      module.id === moduleId ? { ...module, x: nx, y: ny } : module,
    ),
  };
}

export interface ModulePatch {
  name?: string;
  width?: number;
  depth?: number;
  note?: string;
}

export function patchModule(graph: DesignGraph, moduleId: string, patch: ModulePatch): DesignGraph {
  return {
    ...graph,
    modules: graph.modules.map((module) => {
      if (module.id !== moduleId) {
        return module;
      }
      const next: DesignModule = { ...module };
      if (patch.name !== undefined) {
        next.name = patch.name.slice(0, MAX_NAME_CHARS);
      }
      if (patch.width !== undefined) {
        next.width = clampWidth(patch.width);
      }
      if (patch.depth !== undefined) {
        next.depth = Math.min(MAX_DEPTH, Math.max(1, Math.trunc(patch.depth)));
      }
      if (patch.note !== undefined) {
        next.note = patch.note.slice(0, 200);
      }
      return next;
    }),
  };
}

export function removeModule(graph: DesignGraph, moduleId: string): DesignGraph {
  return {
    ...graph,
    modules: graph.modules.filter((module) => module.id !== moduleId),
    nets: graph.nets.filter(
      (net) => net.from_module !== moduleId && net.to_module !== moduleId,
    ),
  };
}

export function addPort(
  graph: DesignGraph,
  moduleId: string,
  port: { name: string; direction: PortDirection; width: number },
): DesignGraph {
  return {
    ...graph,
    modules: graph.modules.map((module) => {
      if (module.id !== moduleId || module.ports.length >= MAX_PORTS_PER_MODULE) {
        return module;
      }
      const clean = port.name.trim().slice(0, MAX_NAME_CHARS);
      if (!clean) {
        return module;
      }
      return {
        ...module,
        ports: [
          ...module.ports,
          {
            id: nextPortId(module),
            name: clean,
            direction: port.direction,
            width: clampWidth(port.width),
          },
        ],
      };
    }),
  };
}

export function removePort(graph: DesignGraph, moduleId: string, portId: string): DesignGraph {
  return {
    ...graph,
    modules: graph.modules.map((module) =>
      module.id === moduleId
        ? { ...module, ports: module.ports.filter((port) => port.id !== portId) }
        : module,
    ),
    nets: graph.nets.filter(
      (net) =>
        !(net.from_module === moduleId && net.from_port === portId)
        && !(net.to_module === moduleId && net.to_port === portId),
    ),
  };
}

export interface ConnectResult {
  graph: DesignGraph;
  error: string | null;
}

/** 连线只允许 output → input，且同一条线不能重复；宽不匹配仍允许画，由本地检查报错。 */
export function connect(
  graph: DesignGraph,
  from: { module: string; port: string },
  to: { module: string; port: string },
): ConnectResult {
  if (from.module === to.module) {
    return { graph, error: "A net must connect two different modules." };
  }
  const source = findModule(graph, from.module);
  const target = findModule(graph, to.module);
  const sourcePort = source === null ? null : findPort(source, from.port);
  const targetPort = target === null ? null : findPort(target, to.port);
  if (source === null || target === null || sourcePort === null || targetPort === null) {
    return { graph, error: "One of the selected ports no longer exists." };
  }
  if (sourcePort.direction !== "output" || targetPort.direction !== "input") {
    return { graph, error: "Connect an output port to an input port." };
  }
  const duplicate = graph.nets.some(
    (net) =>
      net.from_module === from.module
      && net.from_port === from.port
      && net.to_module === to.module
      && net.to_port === to.port,
  );
  if (duplicate) {
    return { graph, error: "That connection already exists." };
  }
  if (graph.nets.length >= MAX_NETS) {
    return { graph, error: `A diagram holds at most ${MAX_NETS} nets.` };
  }
  return {
    graph: {
      ...graph,
      nets: [...graph.nets, link(nextNetId(graph), from.module, from.port, to.module, to.port)],
    },
    error: null,
  };
}

export function removeNet(graph: DesignGraph, netId: string): DesignGraph {
  return { ...graph, nets: graph.nets.filter((net) => net.id !== netId) };
}

// ------------------------------------------------------------------ 本地检查

function describeEndpoint(net: DesignNet): string {
  return `${net.from_module}.${net.from_port} → ${net.to_module}.${net.to_port}`;
}

/**
 * 只做图上可判定的事：端点存在性、方向、位宽、重复命名、未驱动端口。
 * 不检查时序、复位优先级或功能正确性——那些必须来自仿真或人工评审。
 */
export function lintDesign(graph: DesignGraph): DesignIssue[] {
  const issues: DesignIssue[] = [];
  const seenNames = new Map<string, string>();
  for (const module of graph.modules) {
    const key = module.name.trim().toLowerCase();
    if (!key) {
      issues.push({
        id: `name-empty:${module.id}`,
        severity: "error",
        message: `A ${module.kind} block has an empty name.`,
        module_id: module.id,
      });
      continue;
    }
    const duplicate = seenNames.get(key);
    if (duplicate !== undefined) {
      issues.push({
        id: `name-dup:${module.id}`,
        severity: "error",
        message: `Duplicate block name "${module.name}" (also used by ${duplicate}).`,
        module_id: module.id,
      });
    } else {
      seenNames.set(key, module.id);
    }
  }

  const drivenInputs = new Set<string>();
  for (const net of graph.nets) {
    const source = findModule(graph, net.from_module);
    const target = findModule(graph, net.to_module);
    const sourcePort = source === null ? null : findPort(source, net.from_port);
    const targetPort = target === null ? null : findPort(target, net.to_port);
    if (source === null || target === null || sourcePort === null || targetPort === null) {
      issues.push({
        id: `net-broken:${net.id}`,
        severity: "error",
        message: `Net ${describeEndpoint(net)} points at a port that no longer exists.`,
        module_id: null,
      });
      continue;
    }
    if (sourcePort.direction !== "output" || targetPort.direction !== "input") {
      issues.push({
        id: `net-direction:${net.id}`,
        severity: "error",
        message: `Net ${describeEndpoint(net)} must go from an output to an input.`,
        module_id: target.id,
      });
      continue;
    }
    drivenInputs.add(`${target.id}:${targetPort.id}`);
    if (sourcePort.width !== targetPort.width) {
      issues.push({
        id: `net-width:${net.id}`,
        severity: "error",
        message:
          `Width mismatch on ${describeEndpoint(net)}: `
          + `${source.name}.${sourcePort.name}[${sourcePort.width}] → `
          + `${target.name}.${targetPort.name}[${targetPort.width}].`,
        module_id: target.id,
      });
    }
  }

  const consumedOutputs = new Set<string>();
  for (const net of graph.nets) {
    consumedOutputs.add(`${net.from_module}:${net.from_port}`);
  }

  for (const module of graph.modules) {
    if (module.kind === "io") {
      continue;
    }
    for (const port of module.ports) {
      if (port.direction === "input" && !drivenInputs.has(`${module.id}:${port.id}`)) {
        issues.push({
          id: `input-open:${module.id}:${port.id}`,
          severity: "warning",
          message: `Input ${module.name}.${port.name} has no driver.`,
          module_id: module.id,
        });
      }
      if (port.direction === "output" && !consumedOutputs.has(`${module.id}:${port.id}`)) {
        issues.push({
          id: `output-open:${module.id}:${port.id}`,
          severity: "warning",
          message: `Output ${module.name}.${port.name} is not connected to anything.`,
          module_id: module.id,
        });
      }
    }
  }

  if (graph.modules.length === 0) {
    issues.push({
      id: "empty",
      severity: "info",
      message: "Add blocks from the library, then drag between ports to wire them.",
      module_id: null,
    });
  }

  return issues;
}

// ---------------------------------------------------------------- 持久化

export function designStorageKey(design: string): string {
  return `cda.rtlCanvas.v1.${design}`;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function readPort(value: unknown): DesignPort | null {
  if (!isRecord(value)) {
    return null;
  }
  const id = value["id"];
  const name = value["name"];
  const direction = value["direction"];
  const width = value["width"];
  if (
    typeof id !== "string"
    || typeof name !== "string"
    || (direction !== "input" && direction !== "output")
    || typeof width !== "number"
  ) {
    return null;
  }
  return { id, name, direction, width: clampWidth(width) };
}

function readModule(value: unknown): DesignModule | null {
  if (!isRecord(value)) {
    return null;
  }
  const id = value["id"];
  const name = value["name"];
  const kind = value["kind"];
  const x = value["x"];
  const y = value["y"];
  const width = value["width"];
  const portsRaw = value["ports"];
  if (
    typeof id !== "string"
    || typeof name !== "string"
    || typeof kind !== "string"
    || typeof x !== "number"
    || typeof y !== "number"
    || typeof width !== "number"
    || !Array.isArray(portsRaw)
  ) {
    return null;
  }
  const ports: DesignPort[] = [];
  for (const raw of portsRaw.slice(0, MAX_PORTS_PER_MODULE)) {
    const port = readPort(raw);
    if (port !== null) {
      ports.push(port);
    }
  }
  const module: DesignModule = {
    id,
    name,
    kind: kind as ModuleKind,
    x: Math.max(0, Math.round(x)),
    y: Math.max(0, Math.round(y)),
    width: clampWidth(width),
    ports,
  };
  const depth = value["depth"];
  if (typeof depth === "number") {
    module.depth = Math.min(MAX_DEPTH, Math.max(1, Math.trunc(depth)));
  }
  const ioDirection = value["io_direction"];
  if (ioDirection === "input" || ioDirection === "output") {
    module.io_direction = ioDirection;
  }
  const note = value["note"];
  if (typeof note === "string") {
    module.note = note.slice(0, 200);
  }
  return module;
}

function readNet(value: unknown): DesignNet | null {
  if (!isRecord(value)) {
    return null;
  }
  const fields = ["id", "from_module", "from_port", "to_module", "to_port"] as const;
  for (const field of fields) {
    if (typeof value[field] !== "string") {
      return null;
    }
  }
  return {
    id: value["id"] as string,
    from_module: value["from_module"] as string,
    from_port: value["from_port"] as string,
    to_module: value["to_module"] as string,
    to_port: value["to_port"] as string,
  };
}

/** 只接受本版本 schema 的完整图；任何形状不对都整张拒绝，不做部分修复。 */
export function parseDesign(value: unknown): DesignGraph | null {
  if (!isRecord(value) || value["schema"] !== DESIGN_SCHEMA_VERSION) {
    return null;
  }
  const design = value["design"];
  const modulesRaw = value["modules"];
  const netsRaw = value["nets"];
  if (typeof design !== "string" || !Array.isArray(modulesRaw) || !Array.isArray(netsRaw)) {
    return null;
  }
  const modules: DesignModule[] = [];
  for (const raw of modulesRaw.slice(0, MAX_MODULES)) {
    const module = readModule(raw);
    if (module === null) {
      return null;
    }
    modules.push(module);
  }
  const nets: DesignNet[] = [];
  for (const raw of netsRaw.slice(0, MAX_NETS)) {
    const net = readNet(raw);
    if (net === null) {
      return null;
    }
    nets.push(net);
  }
  return { schema: DESIGN_SCHEMA_VERSION, design, modules, nets };
}

export function loadDesign(
  storage: Pick<Storage, "getItem">,
  design: string,
): DesignGraph | null {
  const raw = storage.getItem(designStorageKey(design));
  if (raw === null) {
    return null;
  }
  try {
    const parsed = parseDesign(JSON.parse(raw) as unknown);
    return parsed !== null && parsed.design === design ? parsed : null;
  } catch {
    return null;
  }
}

export function saveDesign(
  storage: Pick<Storage, "setItem">,
  graph: DesignGraph,
): void {
  storage.setItem(designStorageKey(graph.design), JSON.stringify(graph));
}

export function dropDesign(storage: Pick<Storage, "removeItem">, design: string): void {
  storage.removeItem(designStorageKey(design));
}

/** 导出给用户/后端用的紧凑 JSON：只包含画布事实，不含任何运行证据。 */
export function exportDesign(graph: DesignGraph): string {
  return JSON.stringify(graph, null, 2);
}
