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
  design: CanvasAdviceDesignId | null;
  focus_module_id: string | null;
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
  design: CanvasAdviceDesignId | null;
  focus_module: string | null;
  focus_kind: string | null;
  specification_version: number | null;
  specification_digest: string | null;
  neighbours: number;
  ignored_nets: number;
  undriven_inputs: string[];
  width_mismatches: string[];
}

export interface CanvasRunEvidenceFact {
  name: string;
  value: string;
  source: string;
}

export interface CanvasRunEvidence {
  run_kind: "verification" | "orfs";
  run_id: string;
  design_revision_id: string;
  state: string;
  source_checksum: string | null;
  facts: CanvasRunEvidenceFact[];
}

export interface CanvasAdvice {
  summary: string;
  items: CanvasAdviceItem[];
  generated: true;
  provenance: string;
  model: string | null;
  mode: string;
  context: CanvasAdviceContext;
  run_evidence?: CanvasRunEvidence | null;
  disclaimer: string;
}
