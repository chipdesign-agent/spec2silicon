/**
 * 块类型的产品化标签、分组与一句话语义。
 *
 * 只描述模型里已有的字段（kind / io_direction），不引入新的设计概念；
 * Project Explorer、检查器与 AI 助手共用同一套口径，避免三处各写一份。
 */
import type { ModuleKind } from "../rtlDesign";
import type { CanvasBlock } from "./types";

const KIND_LABEL: Record<ModuleKind, string> = {
  io: "Port",
  register: "Register",
  mux: "Mux",
  fifo: "FIFO",
  alu: "ALU",
  logic: "Logic",
  counter: "Counter",
  memory: "Memory",
};

const KIND_DESCRIPTION: Record<ModuleKind, string> = {
  io: "Top-level port of the design",
  register: "Clocked storage element",
  mux: "Combinational selector",
  fifo: "Synchronous FIFO buffer",
  alu: "Combinational arithmetic unit",
  logic: "Combinational logic",
  counter: "Clocked counter",
  memory: "Memory array with read/write ports",
};

export function kindLabel(kind: ModuleKind): string {
  return KIND_LABEL[kind];
}

export function kindDescription(kind: ModuleKind): string {
  return KIND_DESCRIPTION[kind];
}

/** Project Explorer 的固定分组；Subgraphs 由父块下的子项自行展开，不单列。 */
export type ExplorerGroupId = "inputs" | "outputs" | "registers" | "counters" | "memory" | "logic";

export interface ExplorerGroupDef {
  id: ExplorerGroupId;
  title: string;
}

export const EXPLORER_GROUPS: readonly ExplorerGroupDef[] = [
  { id: "inputs", title: "Inputs" },
  { id: "outputs", title: "Outputs" },
  { id: "registers", title: "Registers" },
  { id: "counters", title: "Counters" },
  { id: "memory", title: "Memory" },
  { id: "logic", title: "Logic" },
];

export function explorerGroup(block: CanvasBlock): ExplorerGroupId {
  switch (block.kind) {
    case "io":
      return block.io_direction === "output" ? "outputs" : "inputs";
    case "register":
      return "registers";
    case "counter":
      return "counters";
    case "memory":
    case "fifo":
      return "memory";
    default:
      return "logic";
  }
}

/** 树/检查器里显示的类型角标：IO 块区分 IN / OUT，其余用短标签。 */
export function compactKindLabel(block: CanvasBlock): string {
  if (block.kind === "io") {
    return block.io_direction === "output" ? "OUT" : "IN";
  }
  switch (block.kind) {
    case "register":
      return "REG";
    case "counter":
      return "CNT";
    case "memory":
      return "RAM";
    case "logic":
      return "LOGIC";
    case "mux":
      return "MUX";
    case "alu":
      return "ALU";
    case "fifo":
      return "FIFO";
    default:
      return kindLabel(block.kind).toUpperCase();
  }
}

/** 端口方向 + 位宽的统一写法，例如 `din[7:0] · in`。 */
export function portSummary(port: { name: string; width: number; direction: "input" | "output" }): string {
  const bits = port.width > 1 ? `${port.name}[${port.width - 1}:0]` : port.name;
  return `${bits} · ${port.direction === "input" ? "in" : "out"}`;
}
