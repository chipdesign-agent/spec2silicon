/** 持久优化会话：计划、批准、真实执行与公开摘要，不承载模型思维链。 */
export type OptimizationStatus = "QUEUED" | "ANALYZING" | "WAITING_APPROVAL" | "APPROVED" | "EXECUTING" | "STOP_AFTER_CURRENT" | "COMPLETED" | "BLOCKED" | "CANCELED";
export interface OptimizationBudget { rounds: number; orfs_runs: number; model_calls_per_round: number; wall_seconds: number }
export interface OptimizationTargets {
  objective: "area" | "power" | "timing" | "balanced";
  instance_area_max_um2: number | null; power_max_w: number | null; setup_min_ns: number; hold_min_ns: number;
}
export interface OptimizationCandidate {
  candidate_id: string; kind: "utilization" | "placement" | "rtl";
  rationale: string; risk: string; validation: string; evidence_ids: string[];
  core_utilization: number | null;
  placement: import("./physicalRisk").Placement | null;
  rtl_path: string | null; rtl_edit: { original: string; replacement: string } | null;
}
export interface OptimizationProposal {
  summary: string;
  findings: { title: string; observation: string; hypothesis: string; evidence_ids: string[]; missing_evidence: string[] }[];
  candidates: OptimizationCandidate[];
}
export interface OptimizationRequest {
  baseline_run_id: string; verification_run_id: string | null; history_run_ids: string[]; question: string;
  targets: OptimizationTargets; budget: OptimizationBudget; include_rtl: boolean;
  region_context: import("./physicalRisk").RegionContext | null;
}
export interface OptimizationPlan {
  version: number; checksum: string; evidence_checksum: string; verification_run_id?: string | null; proposal: OptimizationProposal;
  targets: OptimizationTargets; budget: OptimizationBudget; signoff: false;
}
export interface OptimizationApproval {
  expected_version: number; checksum: string; candidate_ids: string[]; auto_parameters: boolean; allow_rtl: boolean;
}
export interface OptimizationView {
  session: { session_id: string; actor: string; design_id: string; request: OptimizationRequest; status: OptimizationStatus;
    version: number; plan_checksum: string | null; created_at: string; event_seq: number; round: number; model_calls: number;
    total_runs: number; reason: string; summary: string; signoff: false; model: { source: string; model: string; revision: number } };
  plan: OptimizationPlan | null;
  messages: { seq: number; role: string; text: string; created_at: string }[];
  trials: { trial_id: string; plan_version: number; candidate: OptimizationCandidate; status: string; reason: string;
    revision_id: string | null; orfs_run_id: string | null; verification_run_id: string | null;
    result: { outcome: string; comparable: boolean; targets_met: boolean | null; improved: boolean | null;
      changes: Record<string, number>; reasons: string[]; signoff: false } | null }[];
}
export interface OptimizationSummary { session_id: string; design_id: string; status: OptimizationStatus; summary: string; version?: number }
export interface OptimizationEvent { seq: number; kind: string; payload: Record<string, unknown>; created_at: string }
export const DEFAULT_OPTIMIZATION_BUDGET: OptimizationBudget = { rounds: 3, orfs_runs: 6, model_calls_per_round: 4, wall_seconds: 86400 };
export const DEFAULT_OPTIMIZATION_TARGETS: OptimizationTargets = { objective: "balanced", instance_area_max_um2: null, power_max_w: null, setup_min_ns: 0, hold_min_ns: 0 };
