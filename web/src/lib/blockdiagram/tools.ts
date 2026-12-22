/**
 * 画布工具状态：Select 或“放置某类块”。
 *
 * 放置工具只携带模型里已有的 kind 与 io 方向；点击画布时由编辑器把它变成
 * 一条 add_blocks 操作，仍然进撤销栈、仍走草稿保存。
 */
import type { ModuleKind, PortDirection } from "../rtlDesign";
import { kindLabel } from "./kinds";

export type CanvasTool =
  | { mode: "select" }
  | { mode: "region" }
  | { mode: "place"; kind: ModuleKind; io?: PortDirection };

export const SELECT_TOOL: CanvasTool = { mode: "select" };

export function placeTool(kind: ModuleKind, io?: PortDirection): CanvasTool {
  return io === undefined ? { mode: "place", kind } : { mode: "place", kind, io };
}

export interface Placement {
  kind: ModuleKind;
  io?: PortDirection;
}

export function placementOf(tool: CanvasTool): Placement | null {
  if (tool.mode !== "place") {
    return null;
  }
  return tool.io === undefined ? { kind: tool.kind } : { kind: tool.kind, io: tool.io };
}

export function toolLabel(tool: CanvasTool): string {
  if (tool.mode === "select") {
    return "Select";
  }
  if (tool.mode === "region") return "Select area";
  if (tool.kind === "io") {
    return tool.io === "output" ? "Out pin" : "In pin";
  }
  return kindLabel(tool.kind);
}

/** 工具与块的等价判断，供工具条高亮用。 */
export function toolMatches(tool: CanvasTool, kind: ModuleKind, io?: PortDirection): boolean {
  if (tool.mode !== "place" || tool.kind !== kind) {
    return false;
  }
  return tool.io === io;
}
