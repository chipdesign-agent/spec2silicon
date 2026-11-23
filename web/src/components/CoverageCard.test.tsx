/** 覆盖率契约及 UI 测试定义；fixture 不构成真实工具执行证据。 */
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ApiClient } from "../api/client";
import type { ArtifactRef, CoverageEvidence, CoveragePolicy, StageResult } from "../api/types";
import { coverageExecutionPassed, coverageQualityLabel } from "../lib/honesty";
import { buildCoveragePolicy, coverageDraft, validateCoveragePolicy } from "../lib/options";
import { CoverageCard } from "./CoverageCard";

vi.mock("./DownloadButton", () => ({ DownloadButton: ({ label }: { label: string }) => <span>{label}</span> }));
afterEach(cleanup);

const source: ArtifactRef = {
  run_id: "coverage-fixture", name: "fixture", version: 1, filename: "report.json",
  checksum: "sha256:" + "a".repeat(64), size_bytes: 100, media_type: "application/json", kind: "REPORT",
  phase: null, created_at: "2026-01-01T00:00:00Z", duplicate_of: null,
};
const policy: CoveragePolicy = { mode: "report-only", thresholds: { line_min: 75, toggle_min: null }, functional_required: false };
function fixture(): CoverageEvidence {
  const line = { hit: 2, total: 4, percent: 50 };
  const toggle = { hit: 3, total: 4, percent: 75 };
  const sim = { results_xml: { ...source, kind: "RESULTS_XML" as const }, execution: source,
    suite: "fixture_suite", tests: 2, expected_tests: 2, failures: 0, skipped: 0, exit_code: 0,
    timed_out: false, waveform: null, failure_window: null };
  return { kind: "coverage", schema_version: 3, results_xml: sim.results_xml, execution: source,
    line, toggle, tests: 2, expected_tests: 2, failures: 0, skipped: 0, exit_code: 0, timed_out: false,
    execution_passed: true, policy, quality: { status: "evaluated", policy,
      metric_checks: [{ thresholds: policy.thresholds!, line_pass: false, toggle_pass: null, passed: false }],
      functional_pass: null, passed: false, reason_code: null },
    suites: [{ suite: sim.suite, expected_tests: 2, expected_test_ids: [], status: "PASSED", simulation: sim,
      reason_code: null, line, toggle, measurement_status: "evaluated", report: source, artifacts: [source] }] };
}

describe("coverage execution and quality", () => {
  it("执行通过与质量不达标独立展示", () => {
    const evidence = fixture();
    expect(coverageExecutionPassed(evidence)).toBe(true);
    expect(coverageQualityLabel(evidence)).toBe("evaluated / not met");
    const stage: StageResult = { stage: "coverage", status: "PASSED", attempt: 0,
      rtl_checksum: source.checksum, reason_code: null, artifacts: [source], simulation: null,
      formal_tasks: [], eda: evidence };
    render(<CoverageCard client={{} as ApiClient} runId="coverage-fixture"
      group={{ stage: "coverage", previous: [], final: stage }} />);
    expect(screen.getByText("evaluated / not met")).toBeTruthy();
    expect(screen.getByText("report-only")).toBeTruthy();
    expect(screen.getByText(/PASSED — all required suites/)).toBeTruthy();
  });

  it("缺失、零分母或评估与真实指标不符不显示达标", () => {
    const evidence = fixture();
    const first = evidence.suites![0]!;
    expect(coverageQualityLabel({ ...evidence, quality: { ...evidence.quality!, passed: true } })).toBe("unknown");
    expect(coverageQualityLabel({ ...evidence, suites: [] })).toBe("unknown");
    expect(coverageQualityLabel({ ...evidence, suites: [{ ...first, report: null }] })).toBe("unknown");
    expect(coverageQualityLabel({ ...evidence, suites: [{ ...first, line: { hit: 0, total: 0, percent: null } }] })).toBe("unknown");
    expect(coverageQualityLabel({ ...evidence, schema_version: 2, quality: undefined })).toBe("legacy / unknown");
  });

  it("某个 suite 缺失或失败时执行聚合不能通过", () => {
    const evidence = fixture();
    const first = evidence.suites![0]!;
    expect(coverageExecutionPassed({ ...evidence, suites: [] })).toBe(false);
    expect(coverageExecutionPassed({ ...evidence, suites: [{ ...first, status: "ERROR", simulation: null }] })).toBe(false);
    expect(coverageExecutionPassed({ ...evidence, suites: [{ ...first,
      simulation: { ...first.simulation!, failures: 1 } }] })).toBe(false);
  });

  it("required 需要显式阈值，functional 不能用于旧包", () => {
    const draft = { ...coverageDraft(), coverageMode: "required" as const };
    expect(validateCoveragePolicy(draft, true, "enhanced-v1").length).toBe(1);
    expect(validateCoveragePolicy({ ...draft, coverageLineMin: "0" }, true, "enhanced-v1")).toEqual([]);
    expect(validateCoveragePolicy({ ...draft, coverageLineMin: "101" }, true, "enhanced-v1").length).toBe(1);
    expect(validateCoveragePolicy({ ...draft, functionalRequired: true }, true, "legacy").length).toBe(1);
    expect(buildCoveragePolicy({ ...draft, coverageLineMin: "0" }).thresholds?.line_min).toBe(0);
    expect(coverageDraft(policy).coverageToggleMin).toBe("");
  });
});
