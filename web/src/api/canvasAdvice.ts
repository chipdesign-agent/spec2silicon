/** Canvas advice 的中立 HTTP 契约；旧 v2 与 v3 工作区端点共用同一形状。 */

export type CanvasAdviceDesignId = "fifo" | "async_fifo" | "apb" | "uart" | "spi" | "axi_lite";

export interface CanvasAdvicePort {
  id: string;
  name: string;
  direction: "input" | "output";
  width: number;
}

export interface CanvasAdviceModule {
  id: string;
  name: string;
  kind: "io" | "register" | "counter" | "mux" | "alu" | "logic" | "fifo" | "memory";
  width: number;
  depth?: number | null;
  ports: CanvasAdvicePort[];
}

export interface CanvasAdviceNet {
  from_module: string;
  from_port: string;
  to_module: string;
  to_port: string;
}

export interface CanvasAdviceRequest {
  design: CanvasAdviceDesignId;
  focus_module_id: string;
  question: string;
  modules: CanvasAdviceModule[];
  nets: CanvasAdviceNet[];
}

export type CanvasAdviceSeverity = "info" | "warning" | "error";
export type CanvasAdviceBasis = "ports" | "wiring" | "specification" | "general";

export interface CanvasAdviceItem {
  title: string;
  detail: string;
  severity: CanvasAdviceSeverity;
  basis: CanvasAdviceBasis;
}

export interface CanvasAdviceContext {
  design: CanvasAdviceDesignId;
  focus_module: string;
  focus_kind: string;
  specification_version: number;
  specification_digest: string;
  neighbours: number;
  ignored_nets: number;
  undriven_inputs: string[];
  width_mismatches: string[];
}

export interface CanvasAdvice {
  summary: string;
  items: CanvasAdviceItem[];
  generated: true;
  provenance: string;
  model: string | null;
  mode: string;
  context: CanvasAdviceContext;
  disclaimer: string;
}
