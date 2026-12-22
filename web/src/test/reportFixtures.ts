/** 仅测试使用的原生证据夹具；摘要由测试字节计算，不用于产品数据。 */
import { Blob as NodeBlob } from "node:buffer";
import { createHash, webcrypto } from "node:crypto";
import { vi } from "vitest";
import type { LogicalRunView } from "../api/workspace";
import type { Counts } from "../lib/reportEvidence";

export function installEvidenceBrowserApis() {
  vi.stubGlobal("Blob", NodeBlob);
  vi.stubGlobal("crypto", webcrypto);
}
export const checksum = (text: string) => `sha256:${createHash("sha256").update(text).digest("hex")}`;
export const scope = { tenant: "tenant", project: "project", workspace: "main" };
export const runId = "c".repeat(32);
const resources = { cpus: 1, memory_mib: 1024, timeout_s: 60 };
export const runView: LogicalRunView = {
  run_id: runId, scope, design_id: "d".repeat(32), design_revision_id: "a".repeat(32), snapshot_hash: checksum("snapshot"),
  binding_checksum: checksum("binding"), workflow_id: "managed-simulation", workflow_version: 2, workflow_sha256: checksum("workflow"),
  spec: { runtime_profile: "managed-simulation", runtime_profile_version: 2, requested_resources: resources, approved_resources: resources },
  state: "PASSED", generation: 4, created_at: "2026-12-01T10:00:00Z", finished_at: "2026-12-01T10:01:00Z", manifest: null,
};
export const xml = '<testsuites><testsuite name="fifo" tests="1" failures="0" skipped="0"><testcase classname="fifo_test" name="reset" time="0.1" /></testsuite></testsuites>';
export const vcd = "$timescale 1ns $end\n$scope module fifo $end\n$var wire 1 ! clk $end\n$upscope $end\n$enddefinitions $end\n#0\n0!\n#5\n1!\n";
export function reportFixture(options: { xml?: string; counts?: Counts; state?: "PASSED" | "FAILED"; version?: number; id?: string; waveform?: boolean } = {}) {
  const run = { ...runView, run_id: options.id ?? runId };
  const attempt = { run_id: run.run_id, scope, job_id: "e".repeat(32), attempt_id: "f".repeat(32), fence: 2 };
  const ref = (name: string, filename: string, body: string) => ({ name, filename, checksum: checksum(body), size_bytes: new TextEncoder().encode(body).length, attempt });
  const text = options.xml ?? xml;
  const counts = options.counts ?? { tests: 1, failures: 0, skipped: 0 };
  const value = { schema_version: 2, generation: options.version ?? 4, state: options.state ?? "PASSED", run,
    stages: [{ stage_id: "simulation", state: options.state ?? "PASSED", reason: null, publication: {
      stage_id: "simulation", snapshot_hash: run.snapshot_hash, attempt, outcome: options.state ?? "PASSED", outputs: [],
      container_execution_id: "c".repeat(32), remote_execution_id: null,
      simulation: { expected_tests: counts.tests, counts, result: ref("results", "results.xml", text),
        tool_execution: ref("tool_execution", "execution.json", "{}"), input_receipt: ref("input_receipt", "inputs.json", "{}"),
        ...(options.waveform ? { waveform: ref("waveform", "dump.vcd", vcd) } : {}) },
    } }],
  };
  const body = JSON.stringify(value);
  return { value, body, xml: text, run: { ...run, state: value.state, manifest: { filename: "manifest.json", version: value.generation, checksum: checksum(body) } } };
}
export function evidenceResponse(text: string, version: number) {
  return new Response(text, { headers: { "Content-Type": "application/octet-stream", "X-Artifact-Checksum": checksum(text), "X-Artifact-Version": String(version) } });
}
export function jsonResponse(value: unknown) {
  return new Response(JSON.stringify(value), { headers: { "Content-Type": "application/json" } });
}

/**
 * 服务端报告投影夹具。
 *
 * 字段逐一对应 `app/workflow/unified/reports.py` 的契约模型；信封约束同样遵守：
 * AVAILABLE 不附带 reason，NOT_SUPPORTED / NOT_PUBLISHED 必须带 reason 且无 payload。
 */
const sourceRef = (stageId: string, name: string, filename: string, body: string) => ({
  stage_id: stageId, name, filename, checksum: checksum(body),
  size_bytes: new TextEncoder().encode(body).length, attempt_id: "f".repeat(32), fence: 2,
});
export const serverTestcaseSource = sourceRef("simulation", "results", "results.xml", xml);
export const serverReportDetail = {
  head: { run_id: runId, version: 4, checksum: checksum("manifest"), size_bytes: 2048, published_state: "PASSED", current_state: "PASSED" },
  design_id: "d".repeat(32), design_revision_id: "a".repeat(32), snapshot_hash: checksum("snapshot"),
  binding_checksum: checksum("binding"), workflow_sha256: checksum("workflow"),
  runtime_profile: "managed-simulation", runtime_profile_version: 2, top_module: "fifo",
  stages: [{
    stage_id: "simulation", state: "PASSED", reason: null, outcome: "PASSED", native_kind: null, summary: null,
    metrics: { tests: 1 }, artifacts: [serverTestcaseSource, sourceRef("simulation", "waveform", "dump.vcd", vcd)],
  }],
  subresources: [
    { kind: "testcases", availability: "AVAILABLE", reason: null },
    { kind: "formal", availability: "NOT_PUBLISHED", reason: "No SymbiYosys report is registered in this manifest." },
    { kind: "synthesis", availability: "NOT_PUBLISHED", reason: "No Yosys cell report is registered in this manifest." },
    { kind: "coverage", availability: "NOT_SUPPORTED", reason: "Coverage parsing belongs to Phase 8 and is not wired." },
    { kind: "mutation", availability: "NOT_PUBLISHED", reason: "No mutation report is registered in this manifest." },
    { kind: "waveform_index", availability: "AVAILABLE", reason: null },
  ],
};
export const serverTestcases = {
  kind: "testcases", availability: "AVAILABLE", reason: null,
  payload: {
    rows: [{ suite: "fifo", classname: "fifo_test", name: "reset", status: "PASSED", seconds: 0.1, message_head: "" },
      { suite: "fifo", classname: "fifo_test", name: "overflow", status: "SKIPPED", seconds: null, message_head: "corner case disabled" }],
    counts: { tests: 2, failures: 0, skipped: 1 }, expected_tests: 2, verdict: "PASS", consistent: true, source: serverTestcaseSource,
  },
};
export const serverFormal = {
  kind: "formal", availability: "AVAILABLE", reason: null,
  payload: {
    stage_id: "formal", verdict: "PASS", metrics: { passed: 1, failed: 0 }, native_status: "PASS", mode: "bmc",
    signoff: false, simulation_pass: false,
    evidence: [sourceRef("formal", "sby_status", "status", "[OK]")],
  },
};
export const serverSynthesis = {
  kind: "synthesis", availability: "AVAILABLE", reason: null,
  payload: {
    stage_id: "synthesis", verdict: "PASS", cells: 12, cell_types: { and2: 4, inv: 8 }, top_module: "fifo",
    signoff: false, simulation_pass: false,
    evidence: [sourceRef("synthesis", "cell_report", "stat.txt", "12 cells")],
  },
};
export const serverWaveformIndex = {
  kind: "waveform_index", availability: "AVAILABLE", reason: null,
  payload: {
    stage_id: "simulation", signals: [{ symbol: "!", name: "clk", path: "fifo.clk", kind: "wire", width: 1, array_range: null, initial: "0", changes: 2 }],
    change_count: 2, first_time: 0, last_time: 5, timescale: "1ns", time_unit_fs: 1000000,
    signals_truncated: false, never_changed: [], source: sourceRef("simulation", "waveform", "dump.vcd", vcd),
  },
};
export const serverWaveformWindow = {
  kind: "waveform_window", availability: "AVAILABLE", reason: null,
  payload: {
    stage_id: "simulation", start_time: 0, end_time: 5,
    points: [{ time: 0, symbol: "!", value: "0", radix: "single" }, { time: 5, symbol: "!", value: "1", radix: "single" }],
    total_points: 2, truncated: false,
    starts: [{ symbol: "!", value: "0", radix: "single", last_time: 0, source: "stream" }],
    source: sourceRef("simulation", "waveform", "dump.vcd", vcd),
  },
};
export const serverComparison = {
  schema_version: 1, kind: "server_manifest_comparison",
  sources: [{ run_id: runId, version: 4, checksum: checksum("manifest") }, { run_id: "b".repeat(32), version: 4, checksum: checksum("other") }],
  rows: [{ field: "design_id", left: "d".repeat(32), right: "d".repeat(32), relation: "SAME" },
    { field: "simulation / tests", left: "1", right: null, relation: "MISSING" }],
  comparability_certified: false, regression_verdict: null,
};
