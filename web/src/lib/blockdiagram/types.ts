/**
 * 块图 v3 的规范化模型。
 *
 * 结构权威仍然是用户画的图；这里只做"按 id 索引 + 支持层级"的存储形状，
 * 不含任何服务端字段、不含运行证据。所有字段都是纯数据，可安全序列化。
 */
import type { ModuleKind, PortDirection } from "../rtlDesign";

export interface Point {
  x: number;
  y: number;
}

export interface Size {
  width: number;
  height: number;
}

export interface Rect {
  x: number;
  y: number;
  width: number;
  height: number;
}

/** 视口：屏幕 = 世界 * k + (x, y)。 */
export interface Viewport {
  x: number;
  y: number;
  k: number;
}

export interface CanvasPort {
  id: string;
  name: string;
  direction: PortDirection;
  width: number;
  /** Display information from an elaborated revision. */
  rtl?: { label: string; direction: PortDirection | "inout" };
}

/** 组合逻辑块可选的门外形；未标注时按名字推断，仍推断不出就用方框。 */
export type GateKind = "and" | "or" | "not" | "xor" | "nand" | "nor";

/**
 * 块。parent_id 为 null 表示根图；非空表示它是该父块的子图成员。
 * collapsed 只影响展示（折叠后子图入口收成图标），不删除子图内容。
 */
export interface CanvasBlock {
  id: string;
  parent_id: string | null;
  name: string;
  kind: ModuleKind;
  x: number;
  y: number;
  /** 数据位宽（展示与检查用）；每个端口还有自己的位宽。 */
  width: number;
  depth?: number;
  io_direction?: PortDirection;
  note?: string;
  ports: CanvasPort[];
  collapsed: boolean;
  /** 仅逻辑块使用：原理图风格下画哪种门。 */
  gate?: GateKind;
}

export interface PortRef {
  block: string;
  port: string;
}

/** scope_id 为 null 表示根图，否则表示该连线属于这个 owner 块的子图。 */
export interface CanvasNet {
  id: string;
  scope_id: string | null;
  from: PortRef;
  to: PortRef;
  /** Connected lanes from an elaborated revision. */
  rtl?: { label: string; width: number; bits: number[] };
}

export interface IdCursor {
  block: number;
  net: number;
}

export interface CanvasDoc {
  schema: 2;
  design: string;
  blocks: Record<string, CanvasBlock>;
  nets: Record<string, CanvasNet>;
  /** 确定性绘制顺序；不存在的 id 会被忽略，缺项按 blocks 的键顺序补齐。 */
  block_order: string[];
  net_order: string[];
  cursor: IdCursor;
}

export interface Selection {
  blocks: string[];
  net: string | null;
}

/** 内部剪贴板：只含被复制的块与两端都在复制集合内的线。 */
export interface Clipboard {
  blocks: CanvasBlock[];
  nets: CanvasNet[];
}

export type IssueSeverity = "error" | "warning" | "info";

export type IssueCode =
  | "name-empty"
  | "name-duplicate"
  | "net-broken"
  | "net-direction"
  | "net-width"
  | "input-open"
  | "output-open"
  | "empty-scope";

/**
 * 一条可定位的问题。grouped 的 warning 带 ports 列表（同一块同一条规则只出一条），
 * 便于问题面板按块折叠而不是逐端口刷屏。
 */
export interface CanvasIssue {
  id: string;
  severity: IssueSeverity;
  code: IssueCode;
  message: string;
  scope_id: string | null;
  block_id: string | null;
  port_id?: string;
  net_id?: string;
  ports?: string[];
}

export interface IssueCounts {
  errors: number;
  warnings: number;
  infos: number;
}
