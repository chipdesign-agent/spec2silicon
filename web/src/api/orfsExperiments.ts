import type { OrfsPpaView, OrfsRunStatus } from "./orfs";

export type ExperimentObjective = "balanced" | "area" | "power" | "timing";

export interface OrfsExperimentRequest {
  baseline_run_id: string;
  verification_run_id: string;
  history_run_ids: string[];
  objective: ExperimentObjective;
}

export interface ExperimentPolicy {
  policy_id: string;
  generator: "fixed-neighbors" | "history-llm" | "utilization-ladder";
  objective: ExperimentObjective;
}

export interface OrfsExperimentSummary {
  experiment_id: string;
  revision_id: string;
  created_at: string;
  state: "active" | "terminal";
}

export interface OrfsExperimentView {
  plan: Pick<OrfsExperimentSummary, "experiment_id" | "revision_id" | "created_at"> & {
    baseline_run_id: string;
    verification_run_id: string;
    control_policy: ExperimentPolicy;
    challenger_policy: ExperimentPolicy;
  };
  trials: {
    run_id: string;
    pair: number;
    arm: "control" | "challenger";
    core_utilization: number;
    status: OrfsRunStatus | null;
  }[];
  decision: {
    outcome: "promoted" | "retained" | "blocked" | "canceled";
    reason: string;
    median_area_improvement: number | null;
    evidence: {
      run_id: string;
      ppa: OrfsPpaView;
      elapsed_seconds: number | null;
      route_drc_violations: number | null;
    }[];
  } | null;
  default_policy: ExperimentPolicy;
}
