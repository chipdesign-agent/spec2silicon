/** 静态矩阵与事件评估展示的测试定义；mock 不表示真实 EDA PASS。 */
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import type { ArtifactRef, Scene, SceneManifest, SimulationEvidence } from "../api/types";
import { functionalCoverageForMatrix, sceneBins } from "../lib/honesty";
import { SceneMatrix } from "./SceneMatrix";

afterEach(cleanup);

const ids: Scene["id"][] = ["data", "boundary", "timing", "backpressure", "configuration", "reset"];
const matrix: SceneManifest = {
  schema_version: 1, verification_package: "enhanced-v1", specification_version: 2,
  design: "fifo", parameter_values: { DATA_WIDTH: [8], DEPTH: [16] }, suite: "fifo_enhanced_test",
  private_ids: ["private_01", "private_02", "private_03"],
  scenes: ids.map((id) => ({ id, title: id, test: `test_${id}`, requirements: ["FR-001"],
    bin_axes: { pattern: ["zero", "ones"] }, formal_properties: ["fifo_data_integrity"] })),
};
const source: ArtifactRef = {
  run_id: "test-run", name: "scene_manifest", version: 1, filename: "scenes.json",
  checksum: "sha256:" + "c".repeat(64), size_bytes: 100, media_type: "application/json", kind: "REPORT",
  phase: null, created_at: "2026-01-01T00:00:00Z", duplicate_of: null,
};
const evidence: SimulationEvidence = {
  results_xml: { ...source, kind: "RESULTS_XML", filename: "results.xml" }, execution: source,
  suite: matrix.suite, bundle_digest: "sha256:" + "a".repeat(64), verification_digest: "sha256:" + "b".repeat(64),
  tests: 6, expected_tests: 6, failures: 0, skipped: 0, exit_code: 0, timed_out: false,
  failure_window: null, waveform: null,
  functional: { schema_version: 1, status: "evaluated", reason: "契约样本", report: source,
    mandatory_total: 12, hit: 11, missing_bins: ["data/pattern=ones"],
    bundle_digest: "sha256:" + "a".repeat(64), verification_digest: "sha256:" + "b".repeat(64), scene_manifest_checksum: source.checksum },
};

describe("SceneMatrix", () => {
  it("登记矩阵只展示 not_run，不依据测试计数产生覆盖", () => {
    render(<SceneMatrix matrix={matrix} mode="registered" simulation={evidence} source={source} />);
    expect(screen.getByText(/静态登记，not_run/)).toBeTruthy();
    expect(screen.queryByText(/91\.7%/)).toBeNull();
    expect(screen.getByText(/private_01, private_02, private_03/)).toBeTruthy();
  });

  it("归档身份匹配才展示真实固定分母和缺失组合", () => {
    render(<SceneMatrix matrix={matrix} mode="archived" simulation={evidence} source={source} />);
    expect(screen.getByText("11/12 (91.7%)")).toBeTruthy();
    expect(screen.getByText("1/2")).toBeTruthy();
    expect(screen.getByText(/Formal 登记属性（非证明）/)).toBeTruthy();
  });

  it("旧报告或续跑没有本轮采样时保留 unknown", () => {
    const view = render(<SceneMatrix matrix={null} mode="archived" />);
    expect(screen.getByText(/legacy \/ unknown/)).toBeTruthy();
    view.rerender(<SceneMatrix matrix={matrix} mode="archived" source={source} />);
    expect(screen.getByText(/不从 test PASS 推算覆盖/)).toBeTruthy();
    expect(screen.queryByText(/100\.0%/)).toBeNull();
  });

  it("拒绝候选、验证、矩阵或分母错配以及不完整报告", () => {
    for (const change of [
      { bundle_digest: "sha256:" + "d".repeat(64) }, { verification_digest: "sha256:" + "d".repeat(64) },
      { scene_manifest_checksum: "sha256:" + "d".repeat(64) }, { mandatory_total: 0 }, { hit: 12 },
      { report: null }, { status: "unknown" as const }, { missing_bins: ["invented/pattern=ones"] },
    ]) {
      const altered = { ...evidence, functional: { ...evidence.functional!, ...change } };
      expect(functionalCoverageForMatrix(matrix, altered, source)).toBeNull();
    }
    expect(functionalCoverageForMatrix(matrix, evidence, null)).toBeNull();
  });

  it("bin 展开顺序确定，零分母与重复维度不算完整", () => {
    const scene = { ...matrix.scenes[0]!, bin_axes: { z: ["one", "two"], a: ["zero"] } };
    expect(sceneBins(scene)).toEqual(["data/a=zero/z=one", "data/a=zero/z=two"]);
    expect(sceneBins({ ...scene, bin_axes: {} })).toEqual([]);
    expect(sceneBins({ ...scene, bin_axes: { a: ["zero", "zero"] } })).toEqual([]);
  });
});
