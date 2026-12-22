import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, expect, it, vi } from "vitest";
import { createEnterpriseClient } from "../../api/enterprise";
import type { LogicalRunView, ReportItem } from "../../api/workspace";
import { evidenceResponse, installEvidenceBrowserApis, jsonResponse, reportFixture, runId, scope, serverComparison, serverFormal, serverReportDetail, serverSynthesis, serverTestcases, serverWaveformIndex, serverWaveformWindow, xml } from "../../test/reportFixtures";
import { ReportView } from "./ReportView";
import { ReportComparison } from "./ReportComparison";
import { ExecutionLogPanel } from "./ExecutionLogPanel";
import { ReportsList } from "./ReportsList";

beforeEach(installEvidenceBrowserApis);
const root = "/workspaces/tenant/project/main";
const base = `/api/v3${root}/runs/${runId}/manifests/4`;
const reports = `/api/v3${root}/reports`;

/** 服务端报告投影路由：路径去掉查询串后精确匹配。 */
function serverRoute(url: string): Response | null {
  const path = url.split("?")[0];
  if (path === `${reports}/${runId}`) return jsonResponse(serverReportDetail);
  if (path === `${reports}/${runId}/testcases`) return jsonResponse(serverTestcases);
  if (path === `${reports}/${runId}/formal`) return jsonResponse(serverFormal);
  if (path === `${reports}/${runId}/synthesis`) return jsonResponse(serverSynthesis);
  if (path === `${reports}/${runId}/waveform/window`) return jsonResponse(serverWaveformWindow);
  if (path === `${reports}/${runId}/waveform`) return jsonResponse(serverWaveformIndex);
  if (path === `${reports}/${runId}/comparison`) return jsonResponse(serverComparison);
  if (path === `${reports}/${runId}/coverage`) return jsonResponse({ kind: "coverage", availability: "NOT_SUPPORTED", reason: "Coverage parsing belongs to Phase 8 and is not wired." });
  if (path === `${reports}/${runId}/mutation`) return jsonResponse({ kind: "mutation", availability: "NOT_PUBLISHED", reason: "No mutation report is registered in this manifest." });
  return null;
}

/** 服务端报告索引的一行；测试里从夹具的 Run 视图投影出来。 */
function reportItem(run: LogicalRunView): ReportItem {
  return {
    run_id: run.run_id, state: run.state, design_id: run.design_id, design_revision_id: run.design_revision_id,
    workflow_id: run.workflow_id, workflow_version: run.workflow_version,
    manifest_version: run.manifest!.version, manifest_checksum: run.manifest!.checksum,
    created_at: run.created_at, finished_at: run.finished_at ?? null, published_at: null,
    verification_plan_version: run.verification_plan_version ?? null,
  };
}
function mount(handler?: (url: string, init: RequestInit) => Response | Promise<Response>, fixture = reportFixture()) {
  const fetchImpl = vi.fn<typeof fetch>(async (input, init = {}) => {
    const url = String(input);
    if (handler) return handler(url, init);
    const routed = serverRoute(url);
    if (routed) return routed;
    if (url === base) return evidenceResponse(fixture.body, 4);
    return evidenceResponse(xml, 2);
  });
  const client = createEnterpriseClient({ fetchImpl });
  const result = render(<MemoryRouter><ReportView api={client.workspace(scope)} client={client} scope={scope} root={root}
    id={runId} detail={{ run: fixture.run, stages: [], workflow: { workflow_id: "simulation", version: 1, stages: [], edges: [] } }}
    pinnedVersion={4} canManage={false} report onRefresh={vi.fn()} /></MemoryRouter>);
  return { fetchImpl, ...result };
}
it("renders parsed testcase status from verified bytes with native receipt downloads", async () => {
  mount();
  fireEvent.click(await screen.findByRole("button", { name: "View results.xml" }));
  expect(await screen.findByRole("cell", { name: "reset" })).toBeTruthy();
  expect(screen.getByRole("table", { name: "Checksum-verified XML testcases" }).textContent).toContain("PASSED");
  expect(screen.getByRole("button", { name: "Download inputs.json" })).toBeTruthy();
  fireEvent.change(screen.getByLabelText("Testcase status"), { target: { value: "FAILED" } });
  expect(screen.getByText("No matching testcases.")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Cancel run" })).toBeNull();
});
it("rejects tampered XML bytes even when the response repeats the expected checksum", async () => {
  const fixture = reportFixture();
  mount((url) => url === base ? evidenceResponse(fixture.body, 4) : new Response("damaged", { headers: {
    "X-Artifact-Checksum": fixture.value.stages[0]!.publication.simulation.result.checksum, "X-Artifact-Version": "2",
  } }));
  fireEvent.click(await screen.findByRole("button", { name: "View results.xml" }));
  expect(await screen.findByRole("alert")).toBeTruthy();
  expect(screen.queryByRole("table", { name: "Checksum-verified XML testcases" })).toBeNull();
});
it("keeps unsupported manifest schemas unavailable instead of rendering partial guessed data", async () => {
  const fixture = reportFixture();
  const body = JSON.stringify({ ...fixture.value, schema_version: 19 });
  fixture.run.manifest.checksum = evidenceResponse(body, 4).headers.get("X-Artifact-Checksum")!;
  mount(() => evidenceResponse(body, 4), fixture);
  expect(await screen.findByText("Unsupported manifest schema version.")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "View results.xml" })).toBeNull();
});
it("cancels an artifact download and aborts requests on unmount", async () => {
  const fixture = reportFixture();
  const cancel = vi.fn();
  let signal: AbortSignal | null | undefined;
  const result = mount((url, init) => {
    if (url === base) return evidenceResponse(fixture.body, 4);
    signal = init.signal;
    return new Response(new ReadableStream({ cancel }));
  });
  fireEvent.click(await screen.findByRole("button", { name: "View results.xml" }));
  fireEvent.click(await screen.findByRole("button", { name: "Cancel download" }));
  await waitFor(() => expect(signal?.aborted).toBe(true));
  expect(screen.queryByRole("table", { name: "Checksum-verified XML testcases" })).toBeNull();
  result.unmount();
});
it("compares pinned manifests read-only and keeps absent metrics unknown", async () => {
  const left = reportFixture();
  const right = reportFixture({ id: "b".repeat(32), state: "FAILED", counts: { tests: 1, failures: 1, skipped: 0 } });
  const requests: string[] = [];
  const client = createEnterpriseClient({ fetchImpl: vi.fn<typeof fetch>(async (url, init) => {
    expect(init?.method ?? "GET").toBe("GET"); requests.push(String(url));
    const routed = serverRoute(String(url));
    if (routed) return routed;
    return evidenceResponse(String(url).includes(runId) ? left.body : right.body, 4);
  }) });
  render(<MemoryRouter><ReportComparison api={client.workspace(scope)} scope={scope}
    reports={[reportItem(left.run), reportItem(right.run)]} root={root} /></MemoryRouter>);
  fireEvent.click(screen.getByText("Compare pinned reports"));
  fireEvent.change(screen.getByLabelText("Left report"), { target: { value: runId } });
  fireEvent.change(screen.getByLabelText("Right report"), { target: { value: right.run.run_id } });
  fireEvent.click(screen.getByRole("button", { name: "Compare evidence" }));
  const table = await screen.findByRole("table", { name: "Pinned manifest facts" });
  expect(table.textContent).toContain("simulation / failures");
  expect(screen.getByText(/Comparability is not certified/)).toBeTruthy();
  fireEvent.click(screen.getByLabelText("Differences only"));
  expect(within(table).queryByText("Snapshot")).toBeNull();
  // 本地对比仍然只读两份清单字节，不下载任何 artifact；服务端对比只多一次只读 JSON 读。
  const manifestReads = requests.filter((url) => url.endsWith("/manifests/4"));
  expect(manifestReads).toHaveLength(2);
  expect(requests.filter((url) => !url.endsWith("/manifests/4"))).toEqual([`${reports}/${runId}/comparison?with_run_id=${"b".repeat(32)}&version=4&with_version=4`]);
  const serverTable = await screen.findByRole("table", { name: "Facts compared by the service" });
  expect(serverTable.textContent).toContain("MISSING");
  expect(screen.getByText(/Comparability certified: false/)).toBeTruthy();
});
it("asks the service to filter reports and keeps the pinned manifest links", async () => {
  const a = reportFixture(), b = reportFixture({ id: "b".repeat(32), state: "FAILED" });
  const requests: string[] = [];
  const client = createEnterpriseClient({ fetchImpl: vi.fn<typeof fetch>(async (url) => {
    requests.push(String(url));
    const filtered = String(url).includes("states=FAILED");
    const items = (filtered ? [b] : [a, b]).map((fixture) => reportItem(fixture.run));
    return new Response(JSON.stringify({ items, next_cursor: null, has_more: false, count: items.length, total: items.length,
      filters: { states: filtered ? ["FAILED"] : [], design_id: null, workflow_id: null, query: null, order: "newest", limit: 50 } }),
    { headers: { "Content-Type": "application/json" } });
  }) });
  render(<MemoryRouter><ReportsList api={client.workspace(scope)} scope={scope} designs={[]} root={root} /></MemoryRouter>);
  // 每行有两个指向同一清单的链接（Run 列与 Manifest 列），所以两行就是四条。
  const manifestLinks = () => screen.getAllByRole("link")
    .filter((link) => (link.getAttribute("href") ?? "").includes("?manifest=4"));
  await waitFor(() => expect(manifestLinks()).toHaveLength(4));
  fireEvent.change(screen.getByLabelText("Report run state"), { target: { value: "FAILED" } });
  await waitFor(() => expect(manifestLinks()).toHaveLength(2));
  expect(manifestLinks().every((link) => (link.getAttribute("href") ?? "").includes(`${b.run.run_id}?manifest=4`))).toBe(true);
  expect(requests.some((url) => url.includes("states=FAILED"))).toBe(true);
  // 搜索串防抖后必须真的变成服务端查询条件，而不是只在已加载页里本地筛。
  fireEvent.change(screen.getByLabelText("Search reports"), { target: { value: "absent" } });
  await waitFor(() => expect(requests.some((url) => url.includes("q=absent"))).toBe(true));
});
it("renders server sub-resources with their published availability instead of zeros", async () => {
  mount();
  fireEvent.click(await screen.findByText("Analysis & availability"));
  const table = await screen.findByRole("table", { name: "Sub-resource availability for this pinned manifest" });
  expect(table.textContent).toContain("Coverage parsing belongs to Phase 8 and is not wired.");
  expect(table.textContent).toContain("No SymbiYosys report is registered in this manifest.");
  fireEvent.click(await screen.findByRole("button", { name: "Ask the service for the coverage verdict" }));
  expect(await screen.findByText("NOT_SUPPORTED: Coverage parsing belongs to Phase 8 and is not wired.")).toBeTruthy();
  // 覆盖率与变异只能报可用性，页面上不得出现任何百分比数字。
  expect(table.textContent).not.toMatch(/\d+(\.\d+)?%/);
  const [testcases] = await screen.findAllByRole("button", { name: "Show on this page" });
  fireEvent.click(testcases!);
  const rows = await screen.findByRole("table", { name: "Server-parsed testcase rows" });
  expect(rows.textContent).toContain("overflow");
  const block = await screen.findByRole("region", { name: "Server-parsed testcases" });
  expect(block.textContent).toContain("expected 2");
  // 服务端明细是懒加载的：没展开的形式化 / 综合段落不得提前发请求。
  expect(screen.queryByRole("region", { name: "Server-parsed formal evidence" })).toBeNull();
});
it("keeps server formal and synthesis evidence labelled as non-signoff and non-simulation", async () => {
  const fixture = reportFixture();
  mount((url) => {
    const path = url.split("?")[0];
    if (path === `${reports}/${runId}`) return jsonResponse({ ...serverReportDetail, subresources: [
      { kind: "testcases", availability: "NOT_PUBLISHED", reason: "No results.xml is registered in this manifest." },
      { kind: "formal", availability: "AVAILABLE", reason: null },
      { kind: "synthesis", availability: "AVAILABLE", reason: null },
      { kind: "coverage", availability: "NOT_SUPPORTED", reason: "Coverage parsing belongs to Phase 8 and is not wired." },
      { kind: "mutation", availability: "NOT_SUPPORTED", reason: "Mutation parsing belongs to Phase 8 and is not wired." },
      { kind: "waveform_index", availability: "NOT_PUBLISHED", reason: "No waveform is registered in this manifest." },
    ] });
    if (path === `${reports}/${runId}/formal`) return jsonResponse(serverFormal);
    if (path === `${reports}/${runId}/synthesis`) return jsonResponse(serverSynthesis);
    if (url === base) return evidenceResponse(fixture.body, 4);
    return evidenceResponse(xml, 2);
  }, fixture);
  const buttons = await screen.findAllByRole("button", { name: "Show on this page" });
  expect(buttons).toHaveLength(2);
  fireEvent.click(buttons[0]!);
  const formal = await screen.findByRole("region", { name: "Server-parsed formal evidence" });
  expect(formal.textContent).toContain("signoff: false");
  expect(formal.textContent).toContain("simulation PASS established: false");
  expect(formal.textContent).toContain("A formal result does not replace a real simulation result.");
  fireEvent.click(buttons[1]!);
  const synthesis = await screen.findByRole("region", { name: "Server-parsed synthesis evidence" });
  expect(synthesis.textContent).toContain("Cells: 12");
  expect(synthesis.textContent).toContain("Area and timing are not derived from these counts.");
  expect(screen.queryByRole("region", { name: "Server-parsed testcases" })).toBeNull();
});
it("shows failed simulation output inline even before a manifest is published", async () => {
  const fixture = reportFixture();
  const jobId = "e".repeat(32);
  const executionId = "f".repeat(32);
  const client = createEnterpriseClient({ fetchImpl: vi.fn<typeof fetch>(async (input) => {
    const url = String(input);
    if (url.endsWith(`/jobs/${jobId}`)) return jsonResponse({
      job: { state: "FINISHED", outcome: "BLOCKED", approved: { cpus: 2, memory_mib: 3072, timeout_s: 3600 } },
      attempts: [{ attempt_id: "attempt-1", attempt: 1, state: "FINISHED", outcome: "BLOCKED", reason: "", historical: false }],
      containers: [{ execution_id: executionId, attempt: 1, state: "exited", exit_code: 1, log_available: true }],
    });
    if (url.endsWith(`/executions/${executionId}/logs`)) return new Response(
      "%Error: Exiting due to warnings\nmake.bundle_sim · exit 2", { headers: { "X-Log-Bytes": "61" } },
    );
    return new Response(null, { status: 404 });
  }) });
  render(<MemoryRouter><ReportView api={client.workspace(scope)} client={client} scope={scope} root={root} id={runId}
    detail={{
      run: { ...fixture.run, state: "BLOCKED", manifest: null },
      stages: [
        { stage_id: "lint", kind: "lint", state: "PASSED", reason: null, job_id: null },
        { stage_id: "simulation", kind: "simulation", state: "BLOCKED", reason: "SIMULATION_RESULT_INVALID", job_id: jobId },
        { stage_id: "synthesis", kind: "synthesis", state: "SKIPPED_DEPENDENCY", reason: null, job_id: null },
      ],
      workflow: { workflow_id: "simulation", version: 1, stages: [], edges: [] },
    }} pinnedVersion={null} onRefresh={vi.fn()} /></MemoryRouter>);
  const stages = screen.getByRole("region", { name: "Stages" });
  expect(within(stages).getByText("SIMULATION_RESULT_INVALID")).toBeTruthy();
  expect((await within(stages).findByLabelText("Execution log")).textContent).toContain("make.bundle_sim · exit 2");
  expect(within(stages).getByRole("button", { name: "Retry job" })).toBeTruthy();
  fireEvent.click(within(stages).getByRole("button", { name: "Hide simulation diagnostics" }));
  expect(within(stages).queryByLabelText("Execution log")).toBeNull();
});

it("labels truncated logs truthfully, renders markup as text, and supports line filtering", async () => {
  const client = createEnterpriseClient({ fetchImpl: vi.fn<typeof fetch>(async () => new Response("line one\n<script>unsafe</script>", { headers: {
    "X-Log-Truncated": "true", "X-Log-Bytes": "32", "X-Log-Ref": "execution/log.txt",
  } })) });
  const { container } = render(<ExecutionLogPanel client={client} scope={scope} executionId="execution" active={false} />);
  const log = await screen.findByLabelText("Execution log");
  expect(screen.getByText(/Truncated prefix/)).toBeTruthy();
  expect(container.querySelector("script")).toBeNull();
  fireEvent.change(screen.getByLabelText("Filter log lines"), { target: { value: "one" } });
  expect(log.textContent).toBe("line one");
});
