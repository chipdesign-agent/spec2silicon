/** 阶段顺序、标签与"最终结果"归并规则；与服务端 ``final_stages()`` 保持一致。 */
import type { StageName, StageResult } from "../api/types";

export const STAGE_ORDER: readonly StageName[] = [
  "spec",
  "design",
  "lint",
  "visible",
  "debug",
  "hidden",
  "coverage",
  "mutation",
  "formal",
  "synth",
  "schematic",
  "backend",
];

export const STAGE_LABELS: Record<StageName, string> = {
  spec: "Specification",
  design: "RTL design",
  lint: "Lint",
  visible: "Visible simulation",
  debug: "Debug",
  hidden: "Hidden regression",
  coverage: "Coverage",
  mutation: "Independent mutation",
  formal: "Formal (SBY)",
  synth: "Synthesis",
  schematic: "Schematic",
  backend: "Backend (demo)",
};

export interface StageGroup {
  stage: StageName;
  /** 最大 attempt 的那一条，代表该阶段最终结论。 */
  final: StageResult;
  /** 更早的 attempt，按尝试顺序排列。 */
  previous: StageResult[];
}

function stageRank(stage: StageName): number {
  const index = STAGE_ORDER.indexOf(stage);
  return index === -1 ? STAGE_ORDER.length : index;
}

/**
 * 同一阶段可能有多次尝试（Debug 后重跑）：最终结果取最大 attempt，
 * 历史尝试保留可展开查看，不把旧尝试的成功混进最终结论。
 */
export function groupStages(stages: readonly StageResult[]): StageGroup[] {
  const byStage = new Map<StageName, StageResult[]>();
  for (const result of stages) {
    const bucket = byStage.get(result.stage);
    if (bucket) {
      bucket.push(result);
    } else {
      byStage.set(result.stage, [result]);
    }
  }

  const groups: StageGroup[] = [];
  for (const [stage, results] of byStage) {
    const ordered = [...results].sort((left, right) => left.attempt - right.attempt);
    const final = ordered[ordered.length - 1];
    if (!final) {
      continue;
    }
    groups.push({ stage, final, previous: ordered.slice(0, -1) });
  }
  return groups.sort((left, right) => stageRank(left.stage) - stageRank(right.stage));
}

export function findStage(groups: readonly StageGroup[], stage: StageName): StageGroup | undefined {
  return groups.find((group) => group.stage === stage);
}

export type Tone = "ok" | "bad" | "warn" | "muted" | "info";

/**
 * 状态到色调的映射。NOT_INSTALLED / LICENSE_UNAVAILABLE / UNSUPPORTED / TIMEOUT
 * 各有独立含义，只共用"灰/黄"色系，不折叠成 FAILED。
 */
export function statusTone(status: string): Tone {
  switch (status) {
    case "PASSED":
    case "PASS":
    case "OK":
      return "ok";
    case "FAILED":
    case "FAIL":
    case "ERROR":
    case "INTERRUPTED":
      return "bad";
    case "BLOCKED":
    case "TIMEOUT":
      return "warn";
    case "PENDING":
    case "RUNNING":
      return "info";
    case "NOT_INSTALLED":
    case "LICENSE_UNAVAILABLE":
    case "UNSUPPORTED":
    case "UNKNOWN":
    default:
      return "muted";
  }
}

/** 徽章文案：保留下划线语义，让"未安装"和"失败"一眼可分。 */
export function statusLabel(status: string): string {
  return status.replace(/_/g, " ").toUpperCase();
}

