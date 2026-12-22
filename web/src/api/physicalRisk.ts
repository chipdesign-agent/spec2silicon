export interface PhysicalRiskEvidence {
  run_id: string;
  revision_id: string;
  status: string;
  report_checksum: string | null;
  facts: { id: string; value: number; unit: string }[];
  findings: { category: string; state: "unknown" | "risk" | "observed"; explanation: string; evidence: string[] }[];
  signoff: boolean;
}

export interface RegionRef {
  bbox_dbu: import("../lib/physical/model").PhysicalBBox;
  um_per_dbu: number;
  def_checksum: string;
}
export interface RegionContext {
  region: RegionRef;
  cells: number; wires: number; nets: number; pins: number;
  origins_per_um2: number; wire_um: number;
  instances: {instance: string; cell: string}[];
  net_names: string[]; pin_names: string[];
  highlighted_net: string | null; selected: string[];
  diagnostics: string[]; partial: boolean;
}

export type Placement = { kind: 'padding'; sites: number } | { kind: 'blockage' } |
  { kind: 'move' | 'macro'; instance: string; x_um: number; y_um: number };

export interface RtlPreview {
  baseline: Omit<PhysicalChange, 'after' | 'placement'>;
  edit: {original: string; replacement: string};
  checksum: string;
}

export interface PhysicalChange {
  placement?: Placement | null;
  baseline_run_id: string;
  design_id: string; revision_id: string; rtl_path: string;
  top: string; platform: string; clock_port: string;
  before: {core_utilization: number; clock_period_ns: number};
  after: {core_utilization: number; clock_period_ns: number};
  region: RegionRef | null;
}

export interface PhysicalRiskAdvice {
  proposal?: PhysicalChange | null;
  rtl_preview?: RtlPreview | null;
  evidence: PhysicalRiskEvidence;
  advice: { summary: string; items: { title: string; explanation: string; next_step: string; evidence: string[] }[] };
  provenance: string;
  mode: string;
  rtl_included: boolean;
}

export type PhysicalEvidenceCategory = "thermal" | "ir_em" | "yield";
export type PhysicalEvidenceSource = "tool_estimate" | "silicon_measurement" | "foundry_report";
export interface PhysicalAttachment {
  id: string;
  category: PhysicalEvidenceCategory;
  source: PhysicalEvidenceSource;
  filename: string;
  conditions: string;
  uploaded_by: string;
  created_at: string;
  checksum: string;
  size_bytes: number;
  version: number;
}
