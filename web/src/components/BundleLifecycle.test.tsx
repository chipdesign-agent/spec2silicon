/** 多文件续跑、真实位置边界及比较测试定义；全部使用契约fixture，未执行。 */
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { ApiClient } from "../api/client";
import * as apiProvider from "../api/provider";
import type { ArtifactRef, CapabilitiesView, DesignConfiguration, DesignView, RTLBundle, RerunRequest, RunDetail, RunRequest, SourceLocation, StageResult } from "../api/types";
import { NewRunPage } from "../pages/NewRunPage";
import { BundleEditor } from "./BundleEditor";
import { boundSourceLocations, FailureFixLinks, failureWindowSignals, publicFailureWindow } from "./FailureFixLinks";
import { RerunPanel } from "./RerunPanel";
import { incomparableReasons } from "./RunCompare";

const checksum = `sha256:${"a".repeat(64)}`;
const contents = { "pkg.sv": "package pkg; endpackage\n", "rtl/fifo.sv": "module fifo;\nendmodule\n", "defs.svh": "`define X 1\n" };
function artifact(name: string, kind: ArtifactRef["kind"] = "RTL", text = "fixture"): ArtifactRef {
  return { run_id: "base", name, kind, version: 1, checksum, size_bytes: new TextEncoder().encode(text).length,
    filename: name.split("/").pop()!, media_type: "text/plain", phase: null, created_at: "2026-11-21T00:00:00Z", duplicate_of: null };
}
const bundle: RTLBundle = { schema_version: 1, top: "fifo", entry_file: "rtl/fifo.sv", parameters: { DATA_WIDTH: 8, DEPTH: 16 },
  include_dirs: ["."], digest: checksum, files: Object.entries(contents).map(([path, text]) => ({ path,
    role: path.endsWith("svh") ? "header" : "source", artifact: artifact(path, "RTL", text) })) };
const lint: StageResult = { stage: "lint", status: "FAILED", attempt: 0, rtl_checksum: checksum, bundle_digest: checksum,
  reason_code: "LINT_FAILED", artifacts: [], simulation: null, formal_tasks: [], eda: null };
function detail(): RunDetail {
  return { run_id: "base", design: "fifo", status: "BLOCKED", submitted_at: "2026-11-21T00:00:00Z", started_at: null,
    finished_at: "2026-11-21T00:00:01Z", isolation: {}, artifact_count: 3, counts: null,
    request: { design: "fifo", requirement: "registered FIFO semantics", spec_source: "registered", llm_mode: null,
      verification_package: "enhanced-v1", parameters: bundle.parameters, rtl: { kind: "registered" } },
    report_artifact: null, errors: [], history: [], artifacts: [], report: { schema_version: 2, run_id: "base", design: "fifo",
      status: "BLOCKED", simulation_status: "FAILED", signoff: false, verification_package: "enhanced-v1", parameters: bundle.parameters,
      rtl: bundle.files[1]!.artifact, rtl_bundle: bundle, specification: artifact("spec", "SPEC"), dependency_manifest: artifact("dependency", "REPORT"),
      request: artifact("request", "REPORT"), stages: [lint], options: { seed: 1, timeout_s: 60, max_debug_attempts: 0,
        trace_format: "none", assertions: false, coverage: false, formal_tasks: [], synth: false, schematic: false, backend: false, pdk_id: null } } };
}
function capabilities(): CapabilitiesView {
  return { api_revision: 3, declaration_only: true, tools_status: "unknown", signoff: false,
    features: { stage_resume: true, rtl_bundle: true, verification_packages: true, scene_matrix: true, formal_registered_tasks: true },
    input_limits: { inline_rtl_bytes: 65536, bundle_files: 32, source_bytes: 1048576, bundle_bytes: 8388608, formal_tasks: 12 },
    profiles: [{ design: "fifo", verification_package: "enhanced-v1", specification_version: 2, parameters: bundle.parameters,
      parameter_values: { DATA_WIDTH: [8], DEPTH: [16] }, visible_suite_ids: ["fifo_enhanced_test"], hidden_scene_ids: ["private_01"],
      formal_tasks: [{ name: "prove_safety", mode: "prove", depth: 64, path: "registered.sby" }] }] };
}
function fileFor(ref: ArtifactRef) {
  const text = contents[ref.name as keyof typeof contents];
  const blob = new Blob([text]);
  Object.defineProperty(blob, "arrayBuffer", { value: async () => new TextEncoder().encode(text).buffer });
  return { blob, filename: ref.filename, checksum: ref.checksum, version: String(ref.version) };
}

describe("native diagnostic and public window boundaries", () => {
  it("rejects null/array/oversized windows and selects the actually failing public suite", () => {
    for (const text of ["null", "[]", "1", '{"samples":[{"signals":[]}]}', JSON.stringify({ samples: Array(65).fill({ signals: { clk: 1 } }) })]) {
      expect(failureWindowSignals(text)).toEqual([]);
    }
    const window = artifact("context", "REPORT");
    const evidence = { results_xml: artifact("xml", "RESULTS_XML"), execution: artifact("execution", "REPORT"),
      tests: 1, failures: 0, skipped: 0, expected_tests: 1, exit_code: 0, timed_out: false, failure_window: null, waveform: null };
    const stage: StageResult = { ...lint, stage: "visible", simulation: { ...evidence,
      additional_suites: [{ ...evidence, failures: 1, failure_window: window }] } };
    expect(publicFailureWindow(stage)).toEqual(window);
    expect(publicFailureWindow({ ...stage, stage: "hidden" })).toBeNull();
  });

  it("links only file/version/checksum/log-matched diagnostics", () => {
    const log = artifact("lint.log", "LOG");
    const location: SourceLocation = { schema_version: 1, tool: "verilator", path: "rtl/fifo.sv", line: 2, column: 1,
      severity: "error", bundle_digest: checksum, artifact: bundle.files[1]!.artifact, evidence: log };
    const stage = { ...lint, artifacts: [log], source_locations: [location] };
    expect(boundSourceLocations(stage, bundle)).toEqual([location]);
    expect(boundSourceLocations(stage, { ...bundle, digest: `sha256:${"b".repeat(64)}` })).toEqual([]);
    expect(boundSourceLocations({ ...stage, source_locations: [{ ...location, artifact: { ...location.artifact, version: 2 } }] }, bundle)).toEqual([]);
    const locate = vi.fn();
    render(<FailureFixLinks client={{} as ApiClient} runId="base" stage={stage} bundle={bundle}
      hasRtl onOpenRtl={vi.fn()} onLocateSignal={vi.fn()} onLocateSource={locate} />);
    fireEvent.click(screen.getByRole("button", { name: /verilator.*rtl\/fifo.sv:2/ }));
    expect(locate).toHaveBeenCalledWith(location);
  });
});

describe("complete bundle editing and registered rerun", () => {
  it("selects the linked file and keeps headers read-only for patch-layout editing", () => {
    const files = bundle.files.map((file) => ({ path: file.path, role: file.role, text: contents[file.path as keyof typeof contents] }));
    const change = vi.fn();
    render(<BundleEditor files={files} entryFile={bundle.entry_file} includeDirs={["."]} lockedLayout
      requestedFile="defs.svh" requestedLine={1} onChange={change} />);
    expect(screen.getByLabelText("defs.svh content")).toHaveProperty("readOnly", true);
    expect(screen.getByRole("tab", { name: /defs.svh/ }).getAttribute("aria-selected")).toBe("true");
  });

  it("loads all bundle files serially and submits only the declared formal task", async () => {
    vi.stubGlobal("crypto", { subtle: { digest: vi.fn(async () => new Uint8Array(32).fill(170).buffer) } });
    const rerunRun = vi.fn(async (_run: string, _payload: RerunRequest, _signal?: AbortSignal) => ({ ...detail(), run_id: "next" }));
    let active = 0;
    let peak = 0;
    const fetchArtifact = vi.fn(async (_run: string, ref: ArtifactRef, _signal?: AbortSignal) => {
      active++;
      peak = Math.max(peak, active);
      await Promise.resolve();
      active--;
      return fileFor(ref);
    });
    const client = { capabilities: vi.fn(async () => capabilities()), fetchArtifact, rerunRun } as unknown as ApiClient;
    render(<MemoryRouter><RerunPanel client={client} run={detail()} requestedFile="rtl/fifo.sv" requestedLine={2} /></MemoryRouter>);
    fireEvent.click(screen.getByLabelText("edit RTL"));
    await screen.findByLabelText("rtl/fifo.sv content");
    expect(fetchArtifact.mock.calls.map((call) => call[1].name)).toEqual(bundle.files.map((file) => file.artifact.name));
    expect(peak).toBe(1);
    fireEvent.click(screen.getByRole("button", { name: "Show options" }));
    fireEvent.click(await screen.findByLabelText(/prove_safety.*prove.*64/));
    fireEvent.click(screen.getByRole("button", { name: "Re-run from design" }));
    await waitFor(() => expect(rerunRun).toHaveBeenCalledTimes(1));
    const payload = rerunRun.mock.calls[0]![1];
    expect(payload.rtl?.kind).toBe("bundle");
    if (payload.rtl?.kind !== "bundle") throw new Error("Expected complete bundle payload");
    expect(payload.rtl.files).toHaveLength(3);
    expect(payload.options?.formal_tasks).toEqual(["prove_safety"]);
    expect(rerunRun.mock.calls[0]![2]).toBeInstanceOf(AbortSignal);
  });

  it("keeps a manually selected file while text changes in another linked layout", () => {
    const files = bundle.files.map((file) => ({ path: file.path, role: file.role, text: contents[file.path as keyof typeof contents] }));
    const props = { entryFile: bundle.entry_file, includeDirs: ["."], requestedFile: "rtl/fifo.sv", onChange: vi.fn() };
    const view = render(<BundleEditor {...props} files={files} />);
    fireEvent.click(screen.getByRole("tab", { name: /pkg.sv/ }));
    view.rerender(<BundleEditor {...props} files={files.map((file) => ({ ...file, text: file.text + "\n" }))} />);
    expect(screen.getByRole("tab", { name: /pkg.sv/ }).getAttribute("aria-selected")).toBe("true");
  });

  it("cancels a pending complete-bundle download when the panel unmounts", async () => {
    let finish!: (file: ReturnType<typeof fileFor>) => void;
    const fetchArtifact = vi.fn((_run: string, _ref: ArtifactRef, _signal?: AbortSignal) =>
      new Promise<ReturnType<typeof fileFor>>((resolve) => { finish = resolve; }));
    const client = { capabilities: vi.fn(async () => capabilities()), fetchArtifact } as unknown as ApiClient;
    const view = render(<MemoryRouter><RerunPanel client={client} run={detail()} /></MemoryRouter>);
    fireEvent.click(screen.getByLabelText("edit RTL"));
    await waitFor(() => expect(fetchArtifact).toHaveBeenCalledTimes(1));
    const signal = fetchArtifact.mock.calls[0]![2]!;
    view.unmount();
    expect(signal.aborted).toBe(true);
    finish(fileFor(bundle.files[0]!.artifact));
    await Promise.resolve();
    expect(fetchArtifact).toHaveBeenCalledTimes(1);
  });

  it("blocks enhanced submission when capabilities are absent", async () => {
    const rerunRun = vi.fn();
    render(<MemoryRouter><RerunPanel client={{ rerunRun } as unknown as ApiClient} run={detail()} /></MemoryRouter>);
    fireEvent.click(screen.getByRole("button", { name: "Re-run from design" }));
    await screen.findByText(/inherited package\/parameter identity/);
    expect(rerunRun).not.toHaveBeenCalled();
  });

  it("blocks EDA-only when original execution environment is unknown", () => {
    const run = detail();
    const evidence = { results_xml: artifact("xml", "RESULTS_XML"), execution: artifact("execution", "REPORT"),
      tests: 1, failures: 0, skipped: 0, expected_tests: 1, exit_code: 0, timed_out: false, failure_window: null, waveform: null };
    run.report = { ...run.report!, options: { ...run.report!.options, coverage: true }, stages:
      ["lint", "visible", "hidden"].map((stage) => ({ ...lint, stage: stage as StageResult["stage"], status: "PASSED",
        simulation: stage === "lint" ? null : evidence })) };
    render(<MemoryRouter><RerunPanel client={{} as ApiClient} run={run} /></MemoryRouter>);
    fireEvent.change(screen.getByLabelText("Entry stage"), { target: { value: "eda" } });
    expect(screen.getByText(/base execution environment is unknown/)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Re-run from eda" })).toHaveProperty("disabled", true);
  });
});

it("does not directly compare unknown environments or different package/parameter identities", () => {
  const left = detail();
  const right = { ...detail(), report: { ...detail().report!, parameters: { DATA_WIDTH: 8, DEPTH: 4 } } };
  expect(incomparableReasons(left, right)).toContain("Parameter configurations differ.");
  expect(incomparableReasons(left, right)).toContain("Complete verification fingerprints are unavailable.");
});

function newRunConfiguration(): DesignConfiguration {
  const profile: DesignView = { design: "fifo", top: "fifo", level: "L0", verification_package: "enhanced-v1",
    ports: [{ name: "clk", direction: "input", width: 1 }], clocks: [],
    parameters: [{ name: "DATA_WIDTH", value: 8 }, { name: "DEPTH", value: 16 }],
    formal_tasks: [
      { name: "prove_safety", mode: "prove", depth: 64, path: "registered.sby" },
      { name: "bmc_integrity_progress", mode: "bmc", depth: 64, path: "registered.sby" },
      { name: "cover_reachability", mode: "cover", depth: 64, path: "registered.sby" },
    ], visible_test: "fifo_test", visible_tests: 1, hidden_tests: 1, reference_model: "model.py",
    spec_path: "spec.yaml", golden_rtl: "fifo.sv", profile_digest: checksum };
  return { profile, parameter_values: { DATA_WIDTH: [8], DEPTH: [16] }, specification: {
    design: "fifo", version: 2, title: "FIFO fixture", parameters: bundle.parameters, ports: profile.ports,
    functional_requirements: [{ id: "FR1", statement: "Contract fixture only", source: "golden" }],
    corner_cases: [], reset_strategy: "synchronous high", clocking: "posedge clk",
  } };
}
function newRunClient(configuration = newRunConfiguration()) {
  const declared = capabilities();
  declared.profiles[0]!.formal_tasks = configuration.profile.formal_tasks;
  return { baseUrl: "http://fixture", hasToken: false,
    designs: vi.fn(async () => ({ items: [{ ...configuration.profile, verification_package: "legacy" as const }], total: 1 })),
    capabilities: vi.fn(async () => declared),
    designConfiguration: vi.fn(async () => configuration),
    createRun: vi.fn(async (_payload: RunRequest, _signal?: AbortSignal) => ({ ...detail(), run_id: "new-run" })),
  };
}
function useNewRunClient(client: unknown) {
  vi.spyOn(apiProvider, "useApi").mockReturnValue({ client: client as ApiClient, baseUrl: "http://fixture",
    token: "", tokenRejected: false, setToken: vi.fn(), signOut: vi.fn() });
}
function RouteProbe() {
  return <output data-testid="new-run-path">{useLocation().pathname}</output>;
}
function NewRunFixture({ visible = true }: { visible?: boolean }) {
  return <MemoryRouter initialEntries={["/runs/new?design=fifo&verification_package=enhanced-v1"]}>
    {visible ? <NewRunPage /> : null}<RouteProbe />
  </MemoryRouter>;
}

describe("new-run capability and lifecycle contracts", () => {
  afterEach(() => vi.restoreAllMocks());

  it("keeps missing-method legacy adapters usable and reports the upgrade boundary", async () => {
    const source = newRunClient();
    const client = { designs: source.designs, createRun: source.createRun };
    useNewRunClient(client);
    render(<MemoryRouter initialEntries={["/runs/new?design=fifo"]}><NewRunPage /><RouteProbe /></MemoryRouter>);
    await screen.findByText(/The versioned specification endpoint is unavailable/);
    fireEvent.change(screen.getByRole("textbox", { name: "Describe the behaviour to build" }), {
      target: { value: "registered FIFO semantics" },
    });
    await waitFor(() => expect(screen.getByRole("button", { name: "Submit run" })).toHaveProperty("disabled", false));
    fireEvent.click(screen.getByRole("button", { name: "Submit run" }));
    await waitFor(() => expect(client.createRun).toHaveBeenCalledTimes(1));
    expect(client.createRun.mock.calls[0]).toHaveLength(1);
    expect(client.createRun.mock.calls[0]![0]).not.toHaveProperty("verification_package");
    await waitFor(() => expect(screen.getByTestId("new-run-path").textContent).toBe("/runs/new-run"));
  });

  it("blocks enhanced input when the configuration method is missing", async () => {
    const source = newRunClient();
    const client = { capabilities: source.capabilities, designs: source.designs, createRun: source.createRun };
    useNewRunClient(client);
    render(<NewRunFixture />);
    await screen.findByText(/The versioned specification endpoint is unavailable/);
    fireEvent.change(screen.getByRole("textbox", { name: "Describe the behaviour to build" }), {
      target: { value: "registered FIFO semantics" },
    });
    expect(screen.getByRole("button", { name: "Submit run" })).toHaveProperty("disabled", true);
    expect(client.createRun).not.toHaveBeenCalled();
  });

  it("shows synchronous configuration failures without crashing the page", async () => {
    const client = { ...newRunClient(), designConfiguration: vi.fn(() => {
      throw new Error("fixture synchronous configuration failure");
    }) };
    useNewRunClient(client);
    render(<NewRunFixture />);
    await screen.findByText("fixture synchronous configuration failure");
    expect(screen.getByRole("button", { name: "Submit run" })).toHaveProperty("disabled", true);
    expect(client.createRun).not.toHaveBeenCalled();
  });

  it("uses the declared Formal limit and still permits deselection", async () => {
    const client = newRunClient();
    const declared = capabilities();
    declared.input_limits.formal_tasks = 1;
    declared.profiles[0]!.formal_tasks = newRunConfiguration().profile.formal_tasks;
    client.capabilities.mockResolvedValue(declared);
    useNewRunClient(client);
    render(<NewRunFixture />);
    fireEvent.click(screen.getByRole("button", { name: "Show" }));
    const prove = await screen.findByRole("checkbox", { name: /prove_safety/ });
    fireEvent.click(prove);
    expect(screen.getByRole("checkbox", { name: /bmc_integrity_progress/ })).toHaveProperty("disabled", true);
    expect(prove).toHaveProperty("disabled", false);
    fireEvent.click(prove);
    expect(screen.getByRole("checkbox", { name: /bmc_integrity_progress/ })).toHaveProperty("disabled", false);
  });

  it("does not submit a loaded specification from a different declared version", async () => {
    const client = newRunClient({ ...newRunConfiguration(), specification: { ...newRunConfiguration().specification, version: 1 } });
    useNewRunClient(client);
    render(<NewRunFixture />);
    await screen.findByText(/loaded specification version differs/);
    expect(screen.getByRole("button", { name: "Submit run" })).toHaveProperty("disabled", true);
    expect(client.createRun).not.toHaveBeenCalled();
  });

  it("aborts enhanced submission and ignores a late response after the page unmounts", async () => {
    let finish!: (run: RunDetail) => void;
    const client = newRunClient();
    client.createRun.mockImplementation((_payload: RunRequest, _signal?: AbortSignal) =>
      new Promise<RunDetail>((resolve) => { finish = resolve; }));
    useNewRunClient(client);
    const view = render(<NewRunFixture />);
    await screen.findByText(/Specification v2;/);
    fireEvent.change(screen.getByRole("textbox", { name: "Describe the behaviour to build" }), {
      target: { value: "registered FIFO semantics" },
    });
    await waitFor(() => expect(screen.getByRole("button", { name: "Submit run" })).toHaveProperty("disabled", false));
    fireEvent.click(screen.getByRole("button", { name: "Submit run" }));
    await waitFor(() => expect(client.createRun).toHaveBeenCalledTimes(1));
    const signal = client.createRun.mock.calls[0]![1]!;
    expect(signal).toBeInstanceOf(AbortSignal);
    view.rerender(<NewRunFixture visible={false} />);
    expect(signal.aborted).toBe(true);
    await act(async () => { finish({ ...detail(), run_id: "late-run" }); });
    expect(screen.getByTestId("new-run-path").textContent).toBe("/runs/new");
  });
});
