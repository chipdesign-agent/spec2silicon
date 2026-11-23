/** Formal/CDC 范围展示测试定义；fixture 不是实际证明，本轮不执行。 */
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ApiClient } from "../api/client";
import type { ArtifactRef, FormalTaskEvidence, RegisteredFormalTask, StageResult, SynthEvidence } from "../api/types";
import { FormalTable } from "./FormalTable";
import { SynthCard } from "./SynthCard";

vi.mock("./DownloadButton", () => ({ DownloadButton: ({ label }: { label: string }) => <span>{label}</span> }));
afterEach(cleanup);
const client = {} as ApiClient;
const digest = "sha256:" + "a".repeat(64);
const report: ArtifactRef = { run_id: "fixture", name: "report", version: 1, filename: "report.json",
  checksum: digest, size_bytes: 1, media_type: "application/json", kind: "REPORT",
  phase: null, created_at: "2026-01-01T00:00:00Z", duplicate_of: null };
const manifest: RegisteredFormalTask = { schema_version: 1, id: "uart_enhanced_integrity",
  purpose: "bmc_integrity_progress", design: "uart", verification_package: "enhanced-v1",
  parameters: { BIT_CYCLES: 868 }, mode: "bmc", depth: 10424, engine: "smtbmc z3",
  source: "registered.sv", template: "enhanced.sby", top: "uart_formal", clocks: ["clk"],
  assumptions: ["registered initial reset"], properties: [{ name: "tx_progress", kind: "assert", scope: "bounded TX only" }],
  structure_dependencies: [], signoff: false, simulation_pass: false };
function formalTask(): FormalTaskEvidence {
  return { schema_version: 2, task_manifest: manifest, task: manifest.id, mode: "bmc", depth: 10424,
    tool_status: "OK", status: "PASS", rtl: { ...report, kind: "RTL" }, report,
    status_file: null, archive: null, assertion_check: null, engine_logs: [], traces: [],
    assertions: 1, covers: 0, bundle_digest: digest, cover_hits: [] };
}
function stage(eda: StageResult["eda"], name: StageResult["stage"]): StageResult {
  return { stage: name, status: "PASSED", attempt: 0, rtl_checksum: digest,
    reason_code: null, artifacts: [report], simulation: null, formal_tasks: [], eda };
}

describe("registered evidence scope", () => {
  it("展示实际868参数深度、假设与有限范围，不替代仿真", () => {
    const final = stage({ kind: "formal", isolation: "none", environment: null,
      tasks: [formalTask()], simulation_pass: false }, "formal");
    render(<FormalTable client={client} runId="fixture" group={{ stage: "formal", previous: [], final }} />);
    expect(screen.getByText("10424")).toBeTruthy();
    expect(screen.getByText(/BIT_CYCLES.*868/)).toBeTruthy();
    expect(screen.getByText("registered initial reset")).toBeTruthy();
    expect(screen.getByText(/bounded TX only/)).toBeTruthy();
    expect(screen.getByText(/never replace simulation/)).toBeTruthy();
  });
  it("旧字段和未执行不补新证据", () => {
    const old = { ...formalTask(), task_manifest: undefined, schema_version: undefined };
    render(<FormalTable client={client} runId="fixture" group={{ stage: "formal", previous: [],
      final: stage({ kind: "formal", isolation: "none", environment: null, tasks: [old], simulation_pass: false }, "formal") }} />);
    expect(screen.getByText(/legacy \/ unknown scope/)).toBeTruthy();
    cleanup();
    render(<FormalTable client={client} runId="fixture" group={undefined} />);
    expect(screen.getByText(/not_run/)).toBeTruthy();
  });
  it("工具不可用没有形式结论", () => {
    const task = { ...formalTask(), tool_status: "UNSUPPORTED" as const, status: null };
    render(<FormalTable client={client} runId="fixture" group={{ stage: "formal", previous: [],
      final: stage({ kind: "formal", isolation: "none", environment: null, tasks: [task], simulation_pass: false }, "formal") }} />);
    expect(screen.getByText(/No formal conclusion/)).toBeTruthy();
    expect(screen.queryByText("PASS")).toBeNull();
  });
  it("CDC CHECKED 显示数字结构及非签核边界", () => {
    const eda: SynthEvidence = { kind: "synth", tool: "yosys", top: "async_fifo", tool_status: "OK",
      isolation: "none", cells: 0, cell_types: {}, area: null, area_unit: null, liberty: null,
      netlist: null, netlist_verilog: null, report, environment: null, signoff: false, simulation_pass: false,
      cdc_rdc: { schema_version: 1, status: "CHECKED", design: "async_fifo", verification_package: "enhanced-v1",
        parameters: { DATA_WIDTH: 8, DEPTH: 4 }, bundle_digest: digest, adapter: "registered_adapter",
        adapter_digest: digest, netlist: null, execution: null, synthesis_report: report, report,
        checks: [{ id: "read_to_write", scope: "connections only", matched: true, reason_code: null }],
        domains: ["write:wclk/wrst"], reason_code: null, limitations: [], signoff: false, simulation_pass: false } };
    render(<SynthCard client={client} runId="fixture" group={{ stage: "synth", previous: [], final: stage(eda, "synth") }} />);
    expect(screen.getByText(/CHECKED · registered_adapter/)).toBeTruthy();
    expect(screen.getByText(/does not prove metastability/)).toBeTruthy();
    expect(screen.getByText(/Single-domain reset/)).toBeTruthy();
  });
});
