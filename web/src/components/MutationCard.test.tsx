/** 变异契约与界面测试定义；fixture 不构成真实 EDA 证据，本轮不执行。 */
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ApiClient } from "../api/client";
import type { ArtifactRef, MutationClass, MutationEvidence, StageResult } from "../api/types";
import { mutationMetrics, mutationQuality } from "../lib/mutation";
import { buildMutationPolicy, mutationDraft, validateMutationPolicy } from "../lib/options";
import { MutationCard } from "./MutationCard";

vi.mock("./DownloadButton", () => ({ DownloadButton: ({ label }: { label: string }) => <span>{label}</span> }));
afterEach(cleanup);
const digest = "sha256:" + "a".repeat(64);
const report: ArtifactRef = { run_id: "fixture-parent", name: "mutation", version: 1, filename: "mutation_report.json",
  checksum: digest, size_bytes: 100, media_type: "application/json", kind: "REPORT",
  phase: null, created_at: "2026-01-01T00:00:00Z", duplicate_of: null };
const classes: MutationClass[] = ["acceptance", "data_path", "boundary", "reset", "timing", "output_hold",
  "configuration_hold", "concurrency"];
function fixture(): MutationEvidence {
  return { kind: "mutation", schema_version: 1, design: "fifo", verification_package: "enhanced-v1",
    parameters: { DATA_WIDTH: 8, DEPTH: 16 }, bundle_digest: digest, specification_digest: digest,
    verification_digest: digest, environment_digest: digest, environment_known: false, plan_digest: digest,
    policy: { mode: "report-only", minimum_score: null },
    control: { status: "PASSED", golden_digest: digest, expected_suites: 4, completed_suites: 4,
      evidence_digest: digest, reason_code: null },
    entries: classes.map((category, index) => ({ id: `opaque_${index}`, category, scene: "data",
      verdict: "SURVIVED", candidate_digest: digest, evidence_digest: digest, reason_code: null })),
    quality_status: "evaluated", quality_passed: null, report, simulation_pass: false };
}

describe("independent mutation evidence", () => {
  it("固定分母与零检出保留，不声称等价或默认阈值达标", () => {
    const evidence = fixture();
    expect(mutationMetrics(evidence)).toMatchObject({ total: 8, readable: 8, killed: 0, score: 0, complete: true });
    expect(mutationQuality(evidence)).toBe("evaluated / no threshold configured");
    const stage: StageResult = { stage: "mutation", status: "PASSED", attempt: 0, rtl_checksum: digest,
      reason_code: null, artifacts: [report], simulation: null, formal_tasks: [], eda: evidence };
    render(<MutationCard client={{} as ApiClient} runId="fixture-parent"
      group={{ stage: "mutation", previous: [], final: stage }} />);
    expect(screen.getByText("Sanitized mutation report")).toBeTruthy();
    expect(screen.getByText("evaluated / no threshold configured")).toBeTruthy();
    expect(screen.getByText(/not equivalence/)).toBeTruthy();
  });

  it("缺失、重复、无效、控制不完整和身份缺失都不产生分数", () => {
    const evidence = fixture();
    const first = evidence.entries[0]!;
    for (const invalid of [
      { ...evidence, entries: evidence.entries.slice(1) },
      { ...evidence, entries: evidence.entries.map(() => first) },
      { ...evidence, entries: evidence.entries.map((entry) => ({ ...entry, verdict: "INVALID" as const })) },
      { ...evidence, control: { ...evidence.control, completed_suites: 3 } },
      { ...evidence, bundle_digest: "unknown" },
    ]) {
      expect(mutationMetrics(invalid).score).toBeNull();
      expect(mutationQuality(invalid)).toBe("unknown");
      expect(mutationMetrics(invalid).total).toBe(8);
    }
    expect(mutationQuality({ ...evidence, policy: { mode: "required", minimum_score: 1 }, quality_passed: false }))
      .toBe("evaluated / not met");
    expect(mutationQuality({ ...evidence, policy: { mode: "required", minimum_score: 1 }, quality_passed: true }))
      .toBe("unknown");
  });

  it("required 必须显式配置阈值，legacy 禁止启用", () => {
    const draft = mutationDraft(true);
    expect(draft.mutationMinimum).toBe("");
    expect(validateMutationPolicy(draft, "legacy")).toHaveLength(1);
    expect(validateMutationPolicy({ ...draft, mutationMode: "required" }, "enhanced-v1")).toHaveLength(1);
    expect(validateMutationPolicy({ ...draft, mutationMode: "required", mutationMinimum: "0" }, "enhanced-v1")).toEqual([]);
    expect(buildMutationPolicy({ ...draft, mutationMinimum: "0" }).minimum_score).toBe(0);
    expect(validateMutationPolicy({ ...draft, mutationMinimum: "101" }, "enhanced-v1")).toHaveLength(1);
    expect(validateMutationPolicy({ ...draft, mutationMinimum: "NaN" }, "enhanced-v1")).toHaveLength(1);
  });

  it("未执行只展示 not_run", () => {
    render(<MutationCard client={{} as ApiClient} runId="fixture-parent" group={undefined} />);
    expect(screen.getByText(/not_run/)).toBeTruthy();
    expect(screen.queryByText("Sanitized mutation report")).toBeNull();
  });
});
