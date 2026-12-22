import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Link, MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, expect, it, vi } from "vitest";
import { evidenceResponse, installEvidenceBrowserApis, reportFixture, serverFormal, serverReportDetail, serverSynthesis, serverTestcases, serverWaveformIndex, serverWaveformWindow } from "../test/reportFixtures";

beforeEach(installEvidenceBrowserApis);

import { createEnterpriseClient } from "../api/enterprise";
import type { VerificationPlanVersion, VerificationTaskView } from "../api/workspace";
import { I18nProvider } from "../i18n/I18nContext";
import { WorkspaceFlow } from "./WorkspaceFlow";

const route = "/workspaces/tenant/project/main";
const api = `/api/v3${route}`;
const design = "d".repeat(32);
const old = "a".repeat(32);
const head = "b".repeat(32);
const run = "c".repeat(32);
const taskId = "e".repeat(32);
const planId = "f".repeat(32);
const csrf = "fixture-csrf";
const path = `${api}/designs/${design}`;
const runPath = `${api}/runs/${run}`;
const reportPath = `${api}/reports/${run}`;
/** 服务端报告投影与其懒加载明细：报告页现在会额外读这些只读端点。 */
function serverEvidenceRoute(url: string): Response | null {
  const base = url.split("?")[0];
  if (base === reportPath) return json(serverReportDetail);
  if (base === `${reportPath}/testcases`) return json(serverTestcases);
  if (base === `${reportPath}/formal`) return json(serverFormal);
  if (base === `${reportPath}/synthesis`) return json(serverSynthesis);
  if (base === `${reportPath}/waveform/window`) return json(serverWaveformWindow);
  if (base === `${reportPath}/waveform`) return json(serverWaveformIndex);
  return null;
}
const scope = { tenant: "tenant", project: "project", workspace: "main" };
const resources = { cpus: 1, memory_mib: 1024, timeout_s: 60 };
const workflow = { workflow_id: "managed-eda", version: 1,
  stages: [{ stage_id: "lint", kind: "lint" }, { stage_id: "simulation", kind: "simulation" }],
  edges: [{ upstream_id: "lint", output_name: "lint", downstream_id: "simulation", input_name: "lint", required: true }] };
const runView = { run_id: run, design_id: design, design_revision_id: old, scope, state: "QUEUED", workflow_id: workflow.workflow_id,
  workflow_version: workflow.version, workflow_sha256: `sha256:${"c".repeat(64)}`, snapshot_hash: `sha256:${"a".repeat(64)}`,
  binding_checksum: `sha256:${"b".repeat(64)}`, generation: 1, created_at: "2026-12-01T10:00:00Z", finished_at: null,
  spec: { runtime_profile: "managed-eda", runtime_profile_version: 1, approved_resources: resources, requested_resources: resources }, manifest: null };
/** 服务端 Run 索引的一页：total 是过滤命中的总量，complete 说明本页是否覆盖全部命中。 */
const runPage = (items: unknown[], overrides: { design_id?: string; total?: number } = {}) => ({
  items, next_cursor: null, has_more: false, count: items.length,
  total: overrides.total ?? items.length, complete: true,
  filters: { states: [], design_id: overrides.design_id ?? null, workflow_id: null, query: null, order: "newest", limit: 50 },
});
const revision = (id: string, seq: number) => ({ design_revision_id: id, seq, top_module: "fifo",
  verification_package: "fifo", snapshot_hash: `sha256:${id.repeat(2)}`, restored_from: null, message: "" });
const designView = { design_id: design, display_name: "FIFO", design_key: "fifo", top_module: "fifo",
  head_revision_id: head, head_seq: 2, draft_version: 0, head: revision(head, 2) };

function json(body: unknown, status = 200, headers: Record<string, string> = {}) {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json", ...headers } });
}

/** 服务端通知流的一页：total 是过滤命中的总量，complete 区分「到底」与「被截断」。 */
function notificationPage(items: unknown[], overrides: Record<string, unknown> = {}) {
  return {
    items, next_cursor: null, has_more: false, count: items.length, total: items.length,
    filters: { kinds: [], run_id: null, limit: 50 },
    available_kinds: ["debug_updated", "patch_decided", "patch_proposed", "patch_updated", "recovery_attempt",
      "run_child_created", "run_manifest_published", "repair_canceled"],
    retention_days: 7, complete: true, ...overrides,
  };
}

function mount(suffix: string, handler: (url: string, request: RequestInit) => Response, allowed = true,
  role: "developer" | "viewer" = "developer",
  notifications: (url: string) => Response = () => json(notificationPage([])), otherCanvas?: string) {
  const fetchImpl = vi.fn<typeof fetch>(async (input, init = {}) => {
    const url = String(input);
    expect(url.startsWith("/api/v3/")).toBe(true);
    expect(init.credentials).toBe("include");
    if (url === "/api/v3/auth/session") return json({ csrf_token: csrf, spaces: allowed ? [
      { tenant: "tenant", project: "project", workspace: "main", role },
    ] : [] });
    if (url === `${runPath}/agent-trace`) return json({ run_id: run, entries: [], debug: null, parent: null });
    if (url.startsWith(`${runPath}/events/page?`)) return json({ run_id: run, items: [], latest_seq: 0 });
    if (url.startsWith(`${runPath}/events?`)) return new Response("", { headers: { "Content-Type": "text/event-stream" } });
    if (url.startsWith(`${api}/notifications?`)) return notifications(url);
    return handler(url, init);
  });
  const client = createEnterpriseClient({ fetchImpl });
  render(<I18nProvider initialLang="en"><MemoryRouter initialEntries={[`${route}${suffix}`]}>
    {otherCanvas ? <Link to={otherCanvas}>Open other test design</Link> : null}
    <Routes>
    <Route path="/workspaces/:tenant/:project/:workspace/*" element={<WorkspaceFlow client={client} />} />
  </Routes></MemoryRouter></I18nProvider>);
  return fetchImpl;
}

it("opens the design overview from a bare design link", async () => {
  const fetchImpl = mount(`/designs/${design}`, (url) => url === path
    ? json(designView)
    : json({ code: "NOT_FOUND", message: "Fixture has no data for this endpoint" }, 404));
  await waitFor(() => expect(fetchImpl.mock.calls.some(([url]) => String(url) === path)).toBe(true));
  expect(screen.queryByRole("heading", { name: "Workspace page not found" })).toBeNull();
});

function task(status: VerificationTaskView["status"] = "open", version = 1): VerificationTaskView {
  return { task_id: taskId, design_id: design, task_key: "fifo-regression", name: "FIFO regression",
    description: "Regression context", status, version, checksum: `sha256:${"e".repeat(64)}`,
    created_by: "user:fixture", created_at: "2026-11-23T10:00:00Z", updated_by: "user:fixture",
    updated_at: "2026-11-23T10:00:00Z", latest_plan_version_id: null, latest_plan_version: null,
    run_count: 0, latest_run_id: null, latest_run_state: null, latest_run_href: null };
}

function plan(version = 1): VerificationPlanVersion {
  return { plan_version_id: version === 1 ? planId : "0".repeat(32), task_id: taskId, version,
    profile: "managed-simulation", profile_version: 2, resources, top_module: null, accept_clamp: true,
    checksum: `sha256:${"f".repeat(64)}`, message: `Plan ${version}`,
    created_by: "user:fixture", created_at: "2026-11-23T10:00:00Z" };
}

const emptyTasks = `${path}/tasks?limit=100&include_archived=true`;
const plansPath = `${api}/tasks/${taskId}/plan-versions`;
const taskRunsPath = `${api}/tasks/${taskId}/runs?limit=100`;
const profilesPath = `${api}/workflow-profiles`;
const profiles = { items: [{ workflow_id: "managed-simulation", version: 2,
  stages: [{ stage_id: "simulation", kind: "simulation" }], edges: [] }], default_resources: resources };

const structureChecksum = `sha256:${"1".repeat(64)}`;
const canonicalDesign = { ...designView, schema: 1, status: "active", draft_authority: "assets" };
function structure(id: string, name: string) {
  return { schema: "rtl-structure@1", design_id: id, presence: "present", net_order: [], nets: {}, cursor: { block: 2, net: 1 },
    block_order: ["b1"], blocks: { b1: { id: "b1", parent_id: null, name, kind: "register", x: 0, y: 0, width: 8,
      depth: null, io_direction: null, note: "", ports: [], collapsed: false, gate: null, configuration: {}, external_source: null } } };
}
function structureView(id: string, name: string) {
  return json({ design_id: id, draft: structure(id, name), structure_version: 1,
    checksum: structureChecksum, semantic_checksum: structureChecksum }, 200, { ETag: '"structure-1"' });
}

it("uses the same canvas for two independent designs and upgrades only the confirmed one", async () => {
  const second = "9".repeat(32);
  const secondPath = `${api}/designs/${second}`;
  const upgradePath = `${path}/structure/legacy-upgrade`;
  const legacy = { version: 4, checksum: structureChecksum };
  let writes = 0;
  const fetchImpl = mount(`/designs/${design}/canvas`, (url, request) => {
    if (url === path) return json({ ...canonicalDesign, draft_authority: writes === 0 ? "legacy" : "assets" });
    if (url === upgradePath && request.method !== "POST") return json({ design_id: design, legacy, draft: structure(design, "first_reg") });
    if (url === upgradePath && request.method === "POST") {
      expect(JSON.parse(String(request.body))).toEqual({ legacy, confirmed: true });
      writes += 1;
      return json({ design_id: design, draft_authority: "assets", replayed: false });
    }
    if (url === `${path}/structure/draft`) return structureView(design, "first_reg");
    if (url === secondPath) return json({ ...canonicalDesign, design_id: second, display_name: "Second design" });
    if (url === `${secondPath}/structure/draft`) return structureView(second, "second_reg");
    return json({}, 404);
  }, true, "developer", undefined, `${route}/designs/${second}/canvas`);
  const add = await screen.findByRole("button", { name: "Add block" }) as HTMLButtonElement;
  expect(add.disabled).toBe(true);
  expect(await screen.findByRole("button", { name: /first_reg$/ })).toBeTruthy();
  expect(fetchImpl.mock.calls.filter(([url]) => url === path)).toHaveLength(1);
  expect(writes).toBe(0);
  expect(screen.queryByRole("button", { name: "Select area" })).toBeNull();
  const upgrade = screen.getByRole("button", { name: "Upgrade this design" }) as HTMLButtonElement;
  expect(upgrade.disabled).toBe(true);
  fireEvent.click(screen.getByLabelText("Confirm upgrade of this saved draft"));
  fireEvent.click(upgrade);
  await screen.findByRole("button", { name: "Select area" });
  expect(writes).toBe(1);
  expect((screen.getByRole("button", { name: "Add block" }) as HTMLButtonElement).disabled).toBe(false);
  fireEvent.click(screen.getByRole("link", { name: "Open other test design" }));
  await screen.findByRole("heading", { name: "Second design" });
  await screen.findByRole("button", { name: /second_reg$/ });
  expect(screen.queryByRole("button", { name: /first_reg$/ })).toBeNull();
  expect(screen.getByRole("button", { name: "Select area" })).toBeTruthy();
  expect(writes).toBe(1);
  expect(fetchImpl.mock.calls.some(([url]) => url === `${path}/draft` || url === `${secondPath}/draft`)).toBe(false);
});

it("keeps task and plan deep links in the unified canvas simulation drawer", async () => {
  mount(`/designs/${design}/canvas?task=${taskId}&plan=${planId}`, url => {
    if (url === path) return json(canonicalDesign);
    if (url === `${path}/structure/draft`) return structureView(design, "first_reg");
    if (url === `${path}/revisions`) return json({ items: [revision(head, 2)] });
    if (url === `${path}/tasks/${taskId}`) return json(task());
    if (url === `${plansPath}/${planId}`) return json(plan());
    if (url === profilesPath) return json(profiles);
    return json({}, 404);
  });
  fireEvent.click(await screen.findByRole("button", { name: "Simulation" }));
  await screen.findByRole("heading", { name: "Verification context" });
  const taskLink = await screen.findByRole("link", { name: "FIFO regression" });
  expect(taskLink.getAttribute("href")).toContain(`${taskId}?plan=${planId}`);
  expect((screen.getByLabelText("Committed revision") as HTMLSelectElement).value).toBe("");
});

it("submits the explicitly selected immutable revision, and reuses the key on a transport retry", async () => {
  const keys: (string | null)[] = [];
  mount(`/designs/${design}/run?revision=${old}`, (url, request) => {
    if (url === path) return json(designView);
    if (url === `${path}/revisions`) return json({ items: [revision(head, 2), revision(old, 1)], next_before_seq: null });
    if (url === `${path}/revisions/${old}`) return json({ revision: revision(old, 1), parameters: {}, constraints: [] });
    if (url === `${api}/workflow-profiles`) return json({ items: [{ workflow_id: "managed-simulation", version: 2,
      stages: [{ stage_id: "simulation", kind: "simulation" }], edges: [] }], default_resources: { cpus: 1, memory_mib: 1024, timeout_s: 60 } });
    if (url === `${path}/runs`) {
      expect(request.method).toBe("POST");
      expect(new Headers(request.headers).get("X-CSRF-Token")).toBe(csrf);
      keys.push(new Headers(request.headers).get("Idempotency-Key"));
      expect(JSON.parse(String(request.body))).toEqual({ design_revision_id: old, profile: "managed-simulation", profile_version: 2,
        top_module: "fifo", resources: { cpus: 1, memory_mib: 1024, timeout_s: 60 }, accept_clamp: false });
      if (keys.length === 1) throw new TypeError("Connection interrupted");
      return json({ run: { run_id: run }, created: false });
    }
    if (url === runPath) return json({ run: runView, stages: [], workflow });
    throw new Error(`Unexpected request: ${request.method} ${url}`);
  });
  const submit = await screen.findByRole("button", { name: "Submit run" }) as HTMLButtonElement;
  await waitFor(() => expect(submit.disabled).toBe(false));
  fireEvent.click(submit);
  await screen.findByRole("alert");
  fireEvent.click(submit);
  await screen.findByRole("heading", { name: `Run ${run}` });
  expect(keys).toHaveLength(2);
  expect(keys[0]).toBeTruthy();
  expect(keys[1]).toBe(keys[0]);
});

it("shows fixed workflow edges and downloads native failed evidence from the pinned manifest", async () => {
  const manifestUrl = `${runPath}/manifests/4`;
  const xmlUrl = `${manifestUrl}/stages/simulation/artifacts/results`;
  const unexpected: string[] = [];
  const fixture = reportFixture({ state: "FAILED", counts: { tests: 7, failures: 7, skipped: 0 } });
  const fetchImpl = mount(`/runs/${run}?manifest=4`, (url) => {
    const routed = serverEvidenceRoute(url);
    if (routed) return routed;
    if (url === runPath) return json({ run: { ...runView, state: "PASSED", manifest: { version: 8 } },
      stages: workflow.stages.map((stage) => ({ ...stage, state: "PASSED" })), workflow });
    if (url === manifestUrl) return evidenceResponse(fixture.body, 4);
    if (url === xmlUrl) return new Response("<testsuites/>", { status: 403 });
    unexpected.push(url);
    throw new Error(`Unexpected request: ${url}`);
  });
  await screen.findByText("Input lint ← lint.lint (required)");
  await screen.findByRole("heading", { name: "simulation · FAILED" });
  expect(screen.getByText("7 tests, 7 failures, 0 skipped")).toBeTruthy();
  expect(screen.getByText("Coverage: not published for this run.")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "View waveform" })).toBeNull();
  expect(screen.getByRole("button", { name: "View results.xml" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Download results.xml" }));
  await screen.findByRole("alert");
  expect(fetchImpl.mock.calls.some(([url]) => url === xmlUrl)).toBe(true);
  expect(unexpected).toEqual([]);
});

it("opens a live event stream for an active run, and only reads history for a published successful run", async () => {
  const pages = `${runPath}/events/page?after_seq=0&limit=200`;
  const stream = `${runPath}/events?after_seq=0`;
  const running = mount(`/runs/${run}`, (url) => {
    if (url === runPath) return json({ run: { ...runView, state: "RUNNING" }, stages: [], workflow });
    throw new Error(`Unexpected request: ${url}`);
  });
  // 先补齐历史事件页，再用同一游标订阅 SSE，断线重连才可能接上。
  const urls = () => running.mock.calls.map(([url]) => String(url));
  await waitFor(() => expect(urls()).toContain(pages));
  await waitFor(() => expect(urls()).toContain(stream));
  expect((running.mock.calls.find(([url]) => String(url) === stream)?.[1]?.signal instanceof AbortSignal)).toBe(true);

  const finished = mount(`/runs/${run}`, (url) => {
    if (url === runPath) return json({ run: { ...runView, state: "PASSED", manifest: { version: 4 },
      finished_at: "2026-12-01T10:02:00Z" }, stages: [], workflow });
    if (url === `${runPath}/manifests/4`) return evidenceResponse(reportFixture().body, 4);
    throw new Error(`Unexpected request: ${url}`);
  });
  await waitFor(() => expect(finished.mock.calls.map(([url]) => String(url))).toContain(pages));
  await waitFor(() => expect(screen.getAllByText("Complete").length).toBe(1));
  expect(finished.mock.calls.map(([url]) => String(url))).not.toContain(stream);
});

it.each(["runs", "reports"])("keeps one repair subscription on the failed %s page and stops after cancellation", async (page) => {
  let canceled = false;
  const fixture = reportFixture({ state: "FAILED", counts: { tests: 7, failures: 7, skipped: 0 } });
  const fetchImpl = mount(`/${page}/${run}`, (url, request) => {
    if (url === runPath) return json({ run: { ...runView, state: "FAILED", manifest: { version: 4 },
      cancel_requested_at: canceled ? "2026-12-07T12:00:00Z" : null }, stages: [
        { stage_id: "simulation", kind: "simulation", state: "FAILED" },
      ], workflow });
    if (url === `${runPath}/manifests/4`) return evidenceResponse(fixture.body, 4);
    if (url === `${runPath}/cancel`) {
      expect(request.method).toBe("POST");
      expect(new Headers(request.headers).get("X-CSRF-Token")).toBe(csrf);
      canceled = true; return json({});
    }
    throw new Error(`Unexpected request: ${url}`);
  });
  await screen.findByRole("heading", { name: "Agent Debug & Patch Review" });
  await waitFor(() => expect(fetchImpl.mock.calls.filter(([url]) => String(url).includes("/events?"))).toHaveLength(1));
  fireEvent.click(screen.getByRole("button", { name: "Events & notifications" }));
  expect(screen.getAllByRole("button", { name: "Pause events" })).toHaveLength(1);
  fireEvent.click(screen.getByRole("button", { name: "Agent debug & patches" }));
  fireEvent.click(screen.getByLabelText("Cancel repair and pending approvals for this parent only"));
  fireEvent.click(screen.getByRole("button", { name: "Cancel repair" }));
  await screen.findByText(/Repair canceled. Child runs are independent/);
  await screen.findByText("Complete");
  const streams = fetchImpl.mock.calls.filter(([url]) => String(url).includes("/events?"));
  expect(streams).toHaveLength(1);
  expect(streams[0]![1]?.signal?.aborted).toBe(true);
  expect(fetchImpl.mock.calls.filter(([url]) => String(url).endsWith("/agent-trace")).length).toBeGreaterThanOrEqual(2);
  expect(screen.queryByRole("button", { name: "Cancel repair" })).toBeNull();
});

it("opens completed stage links on the report with optional activity and repair panels", async () => {
  const fixture = reportFixture();
  mount(`/reports/${run}?design=${design}&manifest=4&stage=simulation`, (url) => {
    const routed = serverEvidenceRoute(url);
    if (routed) return routed;
    if (url === runPath) return json({ run: { ...runView, state: "PASSED", manifest: { version: 4 } },
      stages: workflow.stages.map(stage => ({ ...stage, state: "PASSED" })), workflow });
    if (url === `${runPath}/manifests/4`) return evidenceResponse(fixture.body, 4);
    throw new Error(`Unexpected request: ${url}`);
  });
  await screen.findByRole("heading", { name: "Results & artifacts" });
  expect(screen.getByText("simulation", { selector: ".rc-stage-main strong" }).closest("li")?.getAttribute("aria-current")).toBe("step");
  expect(screen.getAllByRole("link", { name: "View current run" })).toHaveLength(1);
  const events = screen.getByRole("button", { name: "Events & notifications" });
  expect(events.getAttribute("aria-expanded")).toBe("false");
  expect(screen.queryByRole("region", { name: "Run activity" })).toBeNull();
  fireEvent.click(events);
  expect(screen.getByRole("region", { name: "Run activity" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Agent debug & patches" }));
  expect(events.getAttribute("aria-expanded")).toBe("false");
  expect(screen.getByRole("region", { name: "Agent repair" })).toBeTruthy();
});

it("renders checksum-verified results XML without inventing structured testcases", async () => {
  const xml = '<testsuites><testsuite name="fifo_test" tests="7" failures="0" skipped="0"><testcase name="reset" /></testsuite></testsuites>';
  const fixture = reportFixture({ xml, counts: { tests: 7, failures: 0, skipped: 0 } });
  mount(`/reports/${run}?manifest=4`, (url) => {
    const routed = serverEvidenceRoute(url);
    if (routed) return routed;
    if (url === runPath) return json({ run: { ...runView, state: "PASSED", finished_at: "2026-12-01T10:01:00Z",
      manifest: { filename: "manifest-8.json", checksum: `sha256:${"e".repeat(64)}`, version: 8 } }, stages: [], workflow });
    if (url === `${runPath}/manifests/4`) return evidenceResponse(fixture.body, 4);
    if (url === `${runPath}/manifests/4/stages/simulation/artifacts/results`) {
      return evidenceResponse(xml, 2);
    }
    throw new Error(`Unexpected request: ${url}`);
  });
  fireEvent.click(await screen.findByRole("button", { name: "View results.xml" }));
  const evidence = await screen.findByLabelText("results.xml evidence");
  expect(evidence.textContent).toBe(xml);
  expect(screen.queryByRole("cell", { name: "reset" })).toBeNull();
  expect(screen.getByRole("alert").textContent).toContain("Evidence mismatch");
});

it("lists published reports from the server index and links the pinned manifest", async () => {
  const recentOnlyId = "8".repeat(32);
  const checksum = `sha256:${"d".repeat(64)}`;
  const item = (runId: string, designId: string, version: number, state: string) => ({
    run_id: runId, state, design_id: designId, design_revision_id: old, workflow_id: workflow.workflow_id,
    workflow_version: workflow.version, manifest_version: version, manifest_checksum: checksum,
    created_at: "2026-12-01T10:00:00Z", finished_at: "2026-12-01T10:01:00Z", published_at: "2026-12-01T10:02:00Z",
    verification_plan_version: null,
  });
  const items = [item(run, design, 4, "FAILED"), item(recentOnlyId, "9".repeat(32), 2, "PASSED")];
  const requests: string[] = [];
  mount("/reports", (url) => {
    requests.push(url);
    if (url.startsWith(`${api}/reports?`)) return json({ items, next_cursor: null, has_more: false, count: items.length, total: 7,
      filters: { states: [], design_id: null, workflow_id: null, query: null, order: "newest", limit: 50 } });
    if (url === `${api}/designs?limit=100`) return json({ items: [designView] });
    throw new Error(`Unexpected request: ${url}`);
  });
  await screen.findByRole("heading", { name: "Reports" });
  // 计数必须来自服务端 total（过滤命中量），不是已加载页的行数。
  expect(await screen.findByText("2 / 7 reports")).toBeTruthy();
  expect(screen.getAllByRole("row")).toHaveLength(3);
  expect(screen.getByRole("link", { name: "Manifest v4" }).getAttribute("href")).toBe(`${route}/reports/${run}?manifest=4`);
  expect(screen.getByRole("link", { name: "Manifest v2" }).getAttribute("href")).toBe(`${route}/reports/${recentOnlyId}?manifest=2`);
  expect(requests.some((url) => url.includes("order=newest") && url.includes("limit=50"))).toBe(true);
});

it("keeps blocked reports truthful and read-only for viewers without a manifest", async () => {
  const blocked = { ...runView, state: "BLOCKED", finished_at: "2026-12-01T10:02:00Z" };
  const fetchImpl = mount(`/reports/${run}`, (url) => {
    if (url === runPath) return json({ run: blocked, workflow,
      stages: [{ stage_id: "simulation", kind: "simulation", state: "BLOCKED", reason: "required tool unavailable", job_id: null }] });
    throw new Error(`Unexpected request: ${url}`);
  }, true, "viewer");
  await screen.findByRole("heading", { name: `Report ${run}` });
  expect(screen.getByText("BLOCKED")).toBeTruthy();
  expect(screen.getByText(/required tool unavailable/)).toBeTruthy();
  expect(screen.getByText("No authoritative manifest has been published.")).toBeTruthy();
  expect(screen.queryByText("PASSED")).toBeNull();
  expect(screen.queryByRole("button", { name: "Cancel run" })).toBeNull();
  expect(fetchImpl.mock.calls.some(([, init]) => ["POST", "PUT", "PATCH", "DELETE"].includes(init?.method ?? "GET"))).toBe(false);
});

it("rejects a current manifest whose downloaded checksum differs from the run record", async () => {
  const checksum = `sha256:${"d".repeat(64)}`;
  mount(`/reports/${run}?manifest=4`, (url) => {
    if (url === runPath) return json({ run: { ...runView, state: "FAILED", finished_at: "2026-12-01T10:01:00Z",
      manifest: { filename: "manifest-4.json", checksum, version: 4 } }, stages: [], workflow });
    if (url === `${runPath}/manifests/4`) return new Response(JSON.stringify({ schema_version: 2, stages: [{
      stage_id: "simulation", publication: { outcome: "FAILED", outputs: [], simulation: { counts: { tests: 7, failures: 7, skipped: 0 },
        result: { name: "results", filename: "results.xml", checksum } } },
    }] }), { headers: { "Content-Type": "application/json", "X-Artifact-Checksum": `sha256:${"e".repeat(64)}` } });
    throw new Error(`Unexpected request: ${url}`);
  });
  await screen.findByText("The downloaded manifest does not match the run's published checksum.");
  expect(screen.queryByText("7 tests, 7 failures, 0 skipped")).toBeNull();
});

it("shows an unavailable state instead of falling back when reports fail to load", async () => {
  mount("/reports", (url) => {
    if (url === `${api}/designs?limit=100`) return json({ items: [designView] });
    if (url.startsWith(`${api}/reports?`)) return json({ code: "UNAVAILABLE", message: "not enabled" }, 503);
    throw new Error(`Unexpected request: ${url}`);
  });
  await screen.findByRole("heading", { name: "Published reports could not be loaded" });
  expect(screen.getByText(/No legacy fallback was used/)).toBeTruthy();
  // 503 不带工具错误码时只能说是服务故障，不得规约成“这个能力未部署”。
  expect(screen.queryByText("Published reports is not enabled")).toBeNull();
});

it("requires an explicit revision for a task-bound run and returns to its fixed task and plan", async () => {
  const fixedPlan = { ...plan(), resources: { ...resources, cpus: 2 } };
  const boundRun = { ...runView, workflow_id: "managed-simulation", workflow_version: 2,
    verification_task_id: taskId, verification_plan_version_id: planId, verification_plan_version: 1,
    verification_plan_checksum: fixedPlan.checksum };
  const fetchImpl = mount(`/designs/${design}/run?task=${taskId}&plan=${planId}`, (url, request) => {
    if (url === path) return json(designView);
    if (url === `${path}/revisions`) return json({ items: [revision(head, 2), revision(old, 1)], next_before_seq: null });
    if (url === `${path}/revisions/${old}`) return json({ revision: revision(old, 1), parameters: {}, constraints: [] });
    if (url === profilesPath) return json(profiles);
    if (url === `${path}/tasks/${taskId}`) return json(task());
    if (url === `${api}/tasks/${taskId}/plan-versions/${planId}`) return json(fixedPlan);
    if (url === `${path}/runs` && request.method === "POST") {
      expect(JSON.parse(String(request.body))).toEqual({ design_revision_id: old, profile: "managed-simulation", profile_version: 2,
        top_module: null, resources: fixedPlan.resources, accept_clamp: true,
        verification_task_id: taskId, verification_plan_version_id: planId });
      return json({ run: boundRun, created: true }, 201);
    }
    if (url === runPath) return json({ run: boundRun, stages: [], workflow: profiles.items[0] });
    if (url === `${path}/draft`) return json({ version: 0, draft: null });
    if (url === emptyTasks) return json({ items: [task()], total: 1 });
    if (url === plansPath) return json({ items: [fixedPlan], total: 1 });
    if (url === taskRunsPath) return json([boundRun]);
    throw new Error(`Unexpected request: ${request.method} ${url}`);
  });
  const submit = await screen.findByRole("button", { name: "Submit run" }) as HTMLButtonElement;
  await waitFor(() => expect(submit.disabled).toBe(true));
  expect((screen.getByLabelText("Committed revision") as HTMLSelectElement).value).toBe("");
  expect((screen.getByLabelText("Workflow profile") as HTMLSelectElement).disabled).toBe(true);
  expect((screen.getByLabelText("Top module") as HTMLInputElement).value).toBe("");
  expect(fetchImpl.mock.calls.some(([url]) => url === `${path}/revisions/${old}`)).toBe(false);
  fireEvent.change(screen.getByLabelText("Committed revision"), { target: { value: old } });
  await screen.findByText("Snapshot");
  await waitFor(() => expect(submit.disabled).toBe(false));
  fireEvent.click(submit);
  await screen.findByRole("heading", { name: `Run ${run}` });
  expect(screen.getByText(/Plan v1/)).toBeTruthy();
  const back = screen.getByRole("link", { name: taskId });
  // 验证上下文不再回画布的 ?tab=verification，而是直达一级 Tasks 页。
  expect(back.getAttribute("href")).toBe(`${route}/designs/${design}/tasks/${taskId}?plan=${planId}`);
  fireEvent.click(back);
  await screen.findByRole("heading", { name: "FIFO regression" });
  await screen.findByRole("button", { name: /^Plan v1 /, pressed: true });
  expect(screen.getByText(planId, { selector: "code" })).toBeTruthy();
});

it("loads all runs through the server run index without fake pagination", async () => {
  mount("/runs", (url) => {
    if (url.startsWith(`${api}/runs?`)) {
      expect(url).toContain("order=newest");
      expect(url).toContain("limit=50");
      return json(runPage([runView], { total: 3 }));
    }
    if (url === `${api}/designs?limit=100`) return json({ items: [{ ...designView, top_module: "fifo" }], total: 1 });
    if (url.startsWith("/api/v3/implementation/orfs-runs?")) return json({ runs: [] });
    throw new Error(`Unexpected request: ${url}`);
  });
  expect(await screen.findByRole("heading", { name: "Runs" })).toBeTruthy();
  expect(await screen.findByRole("link", { name: /FIFO/ })).toBeTruthy();
  expect(screen.getByRole("table").textContent).toContain("QUEUED");
  // 总数是过滤命中的总量，不是已加载页的行数。
  expect(screen.getByText(/Showing 1 of 3 runs/)).toBeTruthy();
  expect(screen.queryByRole("button", { name: /next page/i })).toBeNull();
});

it("lists persisted workspace activity from the service on the all-runs page", async () => {
  const urls: string[] = [];
  mount("/runs", (url) => {
    if (url.startsWith(`${api}/runs?`)) return json(runPage([runView], { total: 3 }));
    if (url === `${api}/designs?limit=100`) return json({ items: [], total: 0 });
    throw new Error(`Unexpected request: ${url}`);
  }, true, "developer", (url) => {
    urls.push(url);
    return json(notificationPage([{ event_id: 70012, run_id: run, seq: 4, kind: "patch_decided", job_id: null,
      created_at: "2026-12-01T10:03:00Z", payload: { outcome: "applied" } }], { total: 12, complete: false }));
  });
  fireEvent.click(await screen.findByRole("button", { name: "Activity" }));
  expect(await screen.findByRole("heading", { name: "Workspace activity" })).toBeTruthy();
  // 工作区面板不预设 run 范围，只把工作区自己的过滤条件交给服务端。
  expect(urls[0]).toContain(`${api}/notifications?`);
  expect(urls[0]).toContain("limit=50");
  expect(urls[0]).not.toContain("run_id=");
  expect(screen.getByText("1 of 12 recorded events")).toBeTruthy();
  // 服务端没发游标时必须说清这一页被截断，不能把第一页当成全部。
  expect(screen.getByText(/could not issue a continuation cursor/)).toBeTruthy();
  expect(screen.getByText(/retained for 7 days/)).toBeTruthy();
  expect(screen.getByText("patch_decided", { selector: ".state-badge" })).toBeTruthy();
});

it("shows physical runs alongside verification and can focus on physical design", async () => {
  mount("/runs", (url) => {
    if (url.startsWith(`${api}/runs?`)) return json(runPage([]));
    if (url === `${api}/designs?limit=100`) return json({ items: [{ ...designView, top_module: "fifo" }], total: 1 });
    if (url.startsWith("/api/v3/implementation/orfs-runs?")) return json({ runs: [{
      run_id: "physical-1", design_id: design, revision_id: head, top_module: "fifo",
      platform: "sky130hd", status: "succeeded", requested_by: "user", reason: "",
      created_at: "2026-12-01T10:00:00Z", started_at: null, finished_at: null, report: null,
    }] });
    throw new Error(`Unexpected request: ${url}`);
  });
  const link = await screen.findByRole("link", { name: "physical-1" });
  expect(link.getAttribute("href")).toContain("/implementation?run=physical-1");
  fireEvent.click(screen.getByRole("button", { name: "Physical design" }));
  expect(screen.queryByRole("table", { name: "Runs" })).toBeNull();
  expect(screen.getByRole("table", { name: "Physical design runs" })).toBeTruthy();
});

it("shows persisted notifications for a run instead of claiming they are unavailable", async () => {
  const urls: string[] = [];
  mount(`/runs/${run}`, (url) => {
    if (url === runPath) return json({ run: runView, stages: [], workflow });
    throw new Error(`Unexpected request: ${url}`);
  }, true, "developer", (url) => {
    urls.push(url);
    return json(notificationPage([{ event_id: 88, run_id: run, seq: 3, kind: "run_manifest_published", job_id: null,
      created_at: "2026-12-01T10:02:00Z", payload: { version: 4 } }], { filters: { kinds: [], run_id: run, limit: 50 } }));
  });
  expect(await screen.findByRole("heading", { name: "Persistent notifications for this run" })).toBeTruthy();
  expect(urls[0]).toContain(`run_id=${run}`);
  expect(screen.getByText("1 of 1 recorded events")).toBeTruthy();
  expect(screen.getByText("run_manifest_published", { selector: ".state-badge" })).toBeTruthy();
  expect(screen.queryByText(/Persistent notifications are not available here/)).toBeNull();
});

it("shows a service failure instead of an empty success page when runs return 503", async () => {
  mount("/runs", (url) => {
    if (url.startsWith(`${api}/runs?`)) return json({ code: "EXECUTION_UNAVAILABLE", message: "not enabled" }, 503);
    if (url === `${api}/designs?limit=100`) return json({ items: [], total: 0 });
    throw new Error(`Unexpected request: ${url}`);
  });
  expect(await screen.findByRole("heading", { name: "Unified runs could not be loaded" })).toBeTruthy();
  const panel = screen.getByText("Unified runs could not be loaded").closest<HTMLElement>(".capability-notice")!;
  expect(within(panel).getByText(/No legacy fallback was used/)).toBeTruthy();
  expect(screen.queryByText("No runs.")).toBeNull();
  expect(screen.queryByText(/runs matching the current filters/)).toBeNull();
  expect(screen.queryByText("Unified runs is not enabled")).toBeNull();
});

it("keeps the Verify form and immutable revision after a conflicting submission", async () => {
  mount(`/designs/${design}/run?revision=${old}`, (url, request) => {
    if (url === path) return json(designView);
    if (url === `${path}/revisions`) return json({ items: [revision(old, 1)], next_before_seq: null });
    if (url === `${path}/revisions/${old}`) return json({ revision: revision(old, 1), parameters: {}, constraints: [] });
    if (url === profilesPath) return json(profiles);
    if (url === `${path}/runs` && request.method === "POST") {
      expect(JSON.parse(String(request.body)).design_revision_id).toBe(old);
      return json({ code: "CONFLICT", message: "revision binding changed" }, 409);
    }
    throw new Error(`Unexpected request: ${request.method} ${url}`);
  });
  const submit = await screen.findByRole("button", { name: "Submit run" }) as HTMLButtonElement;
  await waitFor(() => expect(submit.disabled).toBe(false));
  fireEvent.click(submit);
  expect(await screen.findByText("CONFLICT (409)")).toBeTruthy();
  expect((screen.getByLabelText("Committed revision") as HTMLSelectElement).value).toBe(old);
  expect(screen.getByRole("navigation", { name: "Design verification breadcrumb" })).toBeTruthy();
  expect(screen.getByRole("heading", { name: "FIFO" })).toBeTruthy();
});

it("disables verification when the workspace has no approved workflow profile", async () => {
  mount(`/designs/${design}/verify`, (url) => {
    if (url === path) return json(designView);
    if (url === `${path}/revisions`) return json({ items: [revision(head, 2)], next_before_seq: null });
    if (url === `${path}/revisions/${head}`) return json({ revision: revision(head, 2), parameters: {}, constraints: [] });
    if (url === profilesPath) return json({ items: [], default_resources: resources });
    throw new Error(`Unexpected request: ${url}`);
  });
  expect(await screen.findByText(/No approved workflow profile is available/)).toBeTruthy();
  await waitFor(() => expect((screen.getByRole("button", { name: "Submit run" }) as HTMLButtonElement).disabled).toBe(true));
});

it("explains forbidden run access without falling back to legacy", async () => {
  mount("/runs", () => json({ code: "FORBIDDEN", message: "denied" }, 403));
  expect(await screen.findByText("You do not have permission to read this resource.")).toBeTruthy();
  expect(screen.queryByText("No runs.")).toBeNull();
});

it("shows a migration notice for historical runs without loading the legacy page", async () => {
  const legacyRunId = "legacy-run-1";
  const fetchImpl = mount(`/legacy-runs/${legacyRunId}`, () => {
    throw new Error("legacy resource lookup must not be issued by the product route");
  });

  expect(await screen.findByRole("heading", { name: "This page has a new home" })).toBeTruthy();
  expect(screen.getByRole("link", { name: "Go to Projects" })).toBeTruthy();
  expect(fetchImpl.mock.calls.some(([input]) => String(input).includes("/legacy-runs/"))).toBe(false);
});

it("does not probe a run in a workspace absent from the session or fall back to legacy", async () => {
  const fetchImpl = mount(`/runs/${run}`, () => { throw new Error("unexpected resource lookup"); }, false);
  await screen.findByRole("heading", { name: "Workspace access unavailable" });
  expect(fetchImpl).toHaveBeenCalledTimes(1);
});

/**
 * 以下两条钉住 P3 的两条深链：路由表里必须真的挂着 workflow 画布页与预检页，
 * 并且 URL 上的 `:taskId` 要一路带到服务端请求里——页面测试自己注册 Route，看不见这层接线。
 */
const ideTaskRoot = `${api}/tasks/${taskId}`;
const sum64 = (char: string) => `sha256:${char.repeat(64)}`;
const workflowCapabilities = { schema: 1, compiler_version: 7, items: [
  { kind: "lint", display: "Lint", inputs: [{ port: "rtl", artifact_type: "rtl_bundle", required: true }],
    outputs: [{ port: "report", artifact_type: "lint_report" }], execution_stage: "lint", verdict_source: true,
    requires_approval: false, requires_simulation_evidence: false, consumes_revision: true, readiness: "ready", config_schema: {} },
  { kind: "simulation", display: "Simulation", inputs: [{ port: "rtl", artifact_type: "rtl_bundle", required: true }],
    outputs: [{ port: "results", artifact_type: "test_results" }], execution_stage: "simulation", verdict_source: true,
    requires_approval: false, requires_simulation_evidence: false, consumes_revision: true, readiness: "unknown", config_schema: {} },
] };
const workflowGraph = {
  schema: 1,
  nodes: [
    { id: "lint_1", kind: "lint", label: "Lint", gate: "all", config: {}, position: { x: 40, y: 40 } },
    { id: "simulation_1", kind: "simulation", label: "Simulate", gate: "all", config: {}, position: { x: 320, y: 40 } },
  ],
  data_edges: [{ source: "lint_1", from: "report", target: "simulation_1", to: "rtl" }],
  control_edges: [],
};
const workflowDraft = {
  schema: 1, task_id: taskId, design_id: design, version: 3, checksum: sum64("1"), semantic_checksum: sum64("2"),
  base_version: 3, graph: workflowGraph, message: "seeded", updated_by: "user:fixture", updated_at: "2026-12-02T10:00:00Z",
  validation: null,
};
const workflowBinding = {
  schema: 1, task_id: taskId, design_id: design, revision_id: head, plan_version_id: planId,
  workflow_version_id: "7".repeat(32), simulator_profile_id: "1".repeat(32), binding_version: 2, checksum: sum64("3"),
  updated_by: "user:fixture", updated_at: "2026-12-02T10:00:00Z",
};
const revisionRow = { revision_id: head, seq: 2, checksum: sum64("4"), created_at: "2026-12-02T10:00:00Z",
  created_by: "user:fixture", message: "head", file_count: 3, top_module: "fifo" };
const planRow = { plan_version_id: planId, task_id: taskId, version: 4, checksum: sum64("5"), message: "plan",
  created_by: "user:fixture", created_at: "2026-12-02T10:00:00Z", profile: "verilator", profile_version: 3,
  top_module: "fifo", assets: [], resources, accept_clamp: true };
const workflowVersionRow = { schema: 1, workflow_version_id: "7".repeat(32), task_id: taskId, design_id: design,
  version: 2, checksum: sum64("6"), dag_checksum: sum64("7"), compiler_version: 7, message: "published",
  created_by: "user:fixture", created_at: "2026-12-02T10:00:00Z", node_count: 2, edge_count: 1 };

/** 两条深链共用的只读回答：任何写请求都直接失败，证明「进页面」本身不产生副作用。 */
function verificationReader(extra: (url: string, request: RequestInit) => Response | null = () => null) {
  return (url: string, request: RequestInit): Response => {
    const method = request.method ?? "GET";
    const override = extra(url, request);
    if (override) return override;
    if (method !== "GET") throw new Error(`deep link must not write: ${method} ${url}`);
    if (url === `${ideTaskRoot}/workflow/capabilities`) return json(workflowCapabilities);
    if (url === `${ideTaskRoot}/workflow/draft`) return json(workflowDraft, 200, { ETag: '"draft-3"' });
    if (url.startsWith(`${ideTaskRoot}/workflow/versions`)) {
      return json({ schema: 1, items: [workflowVersionRow], next_cursor: null, has_more: false });
    }
    if (url === `${ideTaskRoot}/binding`) return json(workflowBinding, 200, { ETag: '"bind-2"' });
    if (url === `${ideTaskRoot}/plan-versions` || url.startsWith(`${ideTaskRoot}/plan-versions?`)) {
      return json({ items: [planRow], total: 1 });
    }
    if (url.startsWith(`${ideTaskRoot}/plan-versions/${planId}/full-input`)) {
      return json({ code: "NOT_FOUND", message: "no schema-2 input registered for this plan version" }, 404);
    }
    if (url.startsWith(`${api}/simulator-profiles?`)) {
      return json({ schema: 1, items: [], next_cursor: null, has_more: false });
    }
    if (url.startsWith(`${api}/simulator-profiles/${"1".repeat(32)}`)) {
      return json({ schema: 1, profile_id: "1".repeat(32), display_name: "Verilator default", status: "active",
        availability: "available", default_version: 3, created_at: "2026-12-01T10:00:00Z", updated_at: "2026-12-02T10:00:00Z",
        default_version_view: null }, 200, { ETag: '"pv-3"' });
    }
    if (url === `${path}/revisions` || url.startsWith(`${path}/revisions?`)) {
      return json({ schema: 1, items: [revisionRow], next_cursor: null, has_more: false });
    }
    if (url.startsWith(`${path}/revisions/${head}`)) {
      return json({ schema: 1, revision_id: head, seq: 2, checksum: sum64("4"), created_at: "2026-12-02T10:00:00Z",
        created_by: "user:fixture", message: "head", file_count: 3,
        source: { top_module: "fifo", rtl_files: [], assets: [] } });
    }
    if (url.startsWith(`${ideTaskRoot}/runs`)) return json([]);
    if (url === path) return json(designView);
    throw new Error(`Unexpected request: ${method} ${url}`);
  };
}

it("routes the verification workflow deep link onto the canvas with the task from the URL", async () => {
  const fetchImpl = mount(`/designs/${design}/tasks/${taskId}/workflow`, verificationReader());
  const urls = () => fetchImpl.mock.calls.map(([input]) => String(input));
  await waitFor(() => expect(document.querySelectorAll("g.workflow-node")).toHaveLength(2));
  await waitFor(() => expect(urls()).toContain(`${ideTaskRoot}/workflow/draft`));
  expect(urls()).toContain(`${ideTaskRoot}/workflow/capabilities`);
  expect(screen.getByText("Node library")).toBeTruthy();
  expect(screen.getByRole("button", { name: "Add Simulation" })).toBeTruthy();
});

it("routes the task preflight deep link onto the preflight page without creating a run", async () => {
  const fetchImpl = mount(`/designs/${design}/tasks/${taskId}/verify`, verificationReader());
  const urls = () => fetchImpl.mock.calls.map(([input]) => String(input));
  expect(await screen.findByText("Preflight not run")).toBeTruthy();
  await waitFor(() => expect(urls()).toContain(`${ideTaskRoot}/binding`));
  // 预检页只读绑定与已登记的固定输入；历史 Plan 没有 schema-2 输入时显示「未登记」而不是伪造通过。
  await waitFor(() => expect(urls()).toContain(`${ideTaskRoot}/plan-versions/${planId}/full-input`));
  expect(urls().some((entry) => entry.includes("verification-previews"))).toBe(false);
  expect(fetchImpl.mock.calls.every(([, init]) => {
    const method = ((init ?? {}) as RequestInit).method;
    return method === undefined || method === "GET";
  })).toBe(true);
});
