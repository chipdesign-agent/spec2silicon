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
