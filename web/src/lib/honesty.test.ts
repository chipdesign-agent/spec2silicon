/** 锁定"是否通过"的判定规则：与服务端 SimulationEvidenceV2.passed 逐条对应。 */
import { describe, expect, it } from "vitest";

import type { ArtifactRef, SimulationEvidence } from "../api/types";
import { coveragePercent, isTerminal, simulationPassed } from "./honesty";

const REF: ArtifactRef = {
  run_id: "run-1",
  name: "results",
  version: 1,
  filename: "results.xml",
  checksum: "sha256:abc",
  size_bytes: 100,
  media_type: "application/xml",
  kind: "RESULTS_XML",
  phase: "visible",
  created_at: "2026-01-01T00:00:00Z",
  duplicate_of: null,
};

function passing(overrides: Partial<SimulationEvidence> = {}): SimulationEvidence {
  return {
    results_xml: REF,
    execution: REF,
    tests: 3,
    failures: 0,
    skipped: 0,
    expected_tests: 3,
    exit_code: 0,
    timed_out: false,
    failure_window: null,
    waveform: null,
    ...overrides,
  };
}

describe("simulationPassed", () => {
  it("accepts a clean run", () => {
    expect(simulationPassed(passing())).toBe(true);
  });

  it("rejects a test count that does not match expected_tests", () => {
    expect(simulationPassed(passing({ tests: 2 }))).toBe(false);
    expect(simulationPassed(passing({ tests: 4 }))).toBe(false);
  });

  it("rejects a non-zero exit code", () => {
    expect(simulationPassed(passing({ exit_code: 1 }))).toBe(false);
  });

  it("rejects a timed out run", () => {
    expect(simulationPassed(passing({ timed_out: true }))).toBe(false);
  });

  it("rejects any failure or skipped test", () => {
    expect(simulationPassed(passing({ failures: 1 }))).toBe(false);
    expect(simulationPassed(passing({ skipped: 1 }))).toBe(false);
  });

  it("所有附加 suite 必须通过，且候选身份相同", () => {
    const main = passing({ suite: "fifo_enhanced_test", bundle_digest: "a".repeat(64) });
    const extra = passing({ suite: "fifo_test", bundle_digest: main.bundle_digest });
    expect(simulationPassed({ ...main, additional_suites: [extra] })).toBe(true);
    for (const change of [{ failures: 1 }, { skipped: 1 }, { tests: 2 }, { timed_out: true },
      { bundle_digest: "b".repeat(64) }, { suite: main.suite }, { additional_suites: [extra] }]) {
      expect(simulationPassed({ ...main, additional_suites: [{ ...extra, ...change }] })).toBe(false);
    }
  });

  it("库存错误或零测试不能通过", () => {
    expect(simulationPassed(passing({ tests: 0, expected_tests: 0 }))).toBe(false);
    const inventory = passing({ suite: "fifo_enhanced_test", expected_test_ids: ["test_data", "test_reset", "test_timing"],
      test_ids: ["test_data", "test_reset", "test_timing"] });
    expect(simulationPassed(inventory)).toBe(true);
    expect(simulationPassed({ ...inventory, test_ids: ["test_data", "test_data", "test_timing"] })).toBe(false);
    expect(simulationPassed({ ...inventory, test_ids: ["test_data", "test_reset", "test_invented"] })).toBe(false);
  });
});

describe("isTerminal", () => {
  it("treats only finished statuses as terminal", () => {
    expect(isTerminal("PASSED")).toBe(true);
    expect(isTerminal("FAILED")).toBe(true);
    expect(isTerminal("BLOCKED")).toBe(true);
    expect(isTerminal("INTERRUPTED")).toBe(true);
    expect(isTerminal("ERROR")).toBe(true);
    expect(isTerminal("RUNNING")).toBe(false);
    expect(isTerminal("PENDING")).toBe(false);
  });
});

describe("coveragePercent", () => {
  it("returns null when there is nothing to cover", () => {
    expect(coveragePercent({ hit: 0, total: 0, percent: null })).toBeNull();
  });

  it("computes a percentage from hit/total", () => {
    expect(coveragePercent({ hit: 2, total: 4, percent: 50 })).toBe(50);
  });
});
