/**
 * UD/runs 与 UD/reports：设计级 Run / Report 入口。
 *
 * 这两页复用 All Runs / All Reports 的同一数据源与同一套表格组件，收窄落在服务端。
 * `GET /runs` 接受 design_id 并用签名游标分页，所以页面必须把「过滤命中的总量」说清楚；
 * 0 行只能说是服务端在这些条件下没报命中，不能说成「这个设计从没跑过」。请求失败更
 * 不能落成空态。
 */
import { render, screen, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { expect, it, vi } from "vitest";

import { createEnterpriseClient, type SpaceRefV3 } from "../api/enterprise";
import { I18nProvider } from "../i18n/I18nContext";
import type { DesignSummary, LogicalRunView } from "../api/workspace";
import { DesignReportsPage, DesignRunsPage } from "./DesignRunsPage";

const scope: SpaceRefV3 = { tenant: "tenant", project: "project", workspace: "main" };
const apiRoot = `/api/v3/workspaces/${scope.tenant}/${scope.project}/${scope.workspace}`;
const root = "/workspaces/tenant/project/main";
const designId = "d".repeat(32);
const otherDesign = "9".repeat(32);
const head = "b".repeat(32);
const runA = "1".repeat(32);
const runB = "2".repeat(32);
const designPath = `${apiRoot}/designs/${designId}`;
// 页内链接是路由地址，不是 API 前缀；两者在断言里必须分开写。
const pagePath = `${root}/designs/${designId}`;
const resources = { cpus: 1, memory_mib: 1024, timeout_s: 60 };

const designSummary: DesignSummary = { design_id: designId, design_key: "fifo", display_name: "FIFO",
  head_revision_id: head, head_seq: 2, draft_version: 0 };
const otherSummary: DesignSummary = { design_id: otherDesign, design_key: "uart", display_name: "UART",
  head_revision_id: head, head_seq: 1, draft_version: 0 };

function run(runId: string, overrides: Partial<LogicalRunView> = {}): LogicalRunView {
  return { run_id: runId, scope, design_id: designId, design_revision_id: head,
    snapshot_hash: `sha256:${"a".repeat(64)}`, binding_checksum: `sha256:${"b".repeat(64)}`,
    workflow_id: "managed-simulation", workflow_version: 2, workflow_sha256: `sha256:${"c".repeat(64)}`,
    spec: { runtime_profile: "managed-simulation", runtime_profile_version: 2,
      requested_resources: resources, approved_resources: resources },
    state: "SUCCEEDED", generation: 1, created_at: "2026-12-01T10:00:00Z",
    finished_at: "2026-12-01T10:00:05Z", manifest: null, ...overrides };
}

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

function runPage(items: LogicalRunView[], overrides: Record<string, unknown> = {}) {
  return {
    items, next_cursor: null, has_more: false, count: items.length, total: items.length, complete: true,
    filters: { states: [], design_id: designId, workflow_id: null, query: null, order: "newest", limit: 50 },
    ...overrides,
  };
}

function mount(
  page: "runs" | "reports",
  handler: (url: string, request: RequestInit) => Response,
) {
  const fetchImpl = vi.fn<typeof fetch>(async (input, init = {}) => {
    const url = String(input);
    expect(url.startsWith("/api/v3/")).toBe(true);
    return handler(url, init);
  });
  const api = createEnterpriseClient({ fetchImpl }).workspace(scope);
  render(<I18nProvider initialLang="en"><MemoryRouter initialEntries={[`${root}/designs/${designId}/${page}`]}>
    <Routes>
      <Route path={`${root}/designs/:designId/${page}`}
        element={page === "runs"
          ? <DesignRunsPage api={api} root={root} designId={designId} />
          : <DesignReportsPage api={api} scope={scope} root={root} designId={designId} />} />
    </Routes>
  </MemoryRouter></I18nProvider>);
  return fetchImpl;
}

function currentPage() {
  const nav = screen.getByRole("navigation", { name: "Design sections" });
  return within(nav).getAllByRole("link")
    .filter((link) => link.getAttribute("aria-current") === "page").map((link) => link.textContent);
}

it("narrows the shared run table on the server and reports the filtered total", async () => {
  const requests: string[] = [];
  mount("runs", (url) => {
    requests.push(url);
    if (url === designPath) return json({ ...designSummary, top_module: "fifo", head: null });
    if (url.startsWith(`${apiRoot}/runs?`)) {
      return json(runPage([run(runA), run(runB, { state: "FAILED", manifest: { filename: "manifest.json", checksum: `sha256:${"d".repeat(64)}`, version: 4 } })], { total: 9 }));
    }
    if (url === `${apiRoot}/designs?limit=100`) return json({ items: [designSummary, otherSummary] });
    throw new Error(`Unexpected request: ${url}`);
  });
  await screen.findByRole("heading", { level: 1, name: "Runs" });
  expect(currentPage()).toEqual(["Runs"]);
  expect(screen.queryByText(/Every run of this design/)).toBeNull();
  // 收窄必须真的进了查询串，而不是拉回整个工作区再在浏览器里筛。
  expect(await screen.findByText("Showing 2 of 9 runs")).toBeTruthy();
  expect(requests.some((url) => url.includes(`design_id=${designId}`))).toBe(true);
  expect(requests.some((url) => url === `${apiRoot}/runs?limit=100`)).toBe(false);
  expect(screen.getByRole("search", { name: "Run filters" })).toBeTruthy();
  // 旧的「只能看到最近 100 条」窗口说明不能再出现。
  expect(screen.queryByText(/no server-side design filter yet/)).toBeNull();
  expect(screen.queryByText(/100 most recent runs/)).toBeNull();
  expect(screen.getByRole("link", { name: runA }).getAttribute("href")).toBe(`${root}/runs/${runA}?design=${designId}`);
  expect(screen.getByRole("link", { name: runB }).getAttribute("href")).toBe(`${root}/runs/${runB}?design=${designId}`);
  expect(screen.getByRole("button", { name: "Refresh runs" })).toBeTruthy();
  // 设计级页面已经固定了 design_id，不再给一个会误导的全局设计下拉。
  expect(screen.queryByLabelText("Design")).toBeNull();
  expect(screen.getAllByRole("link", { name: "All Runs" })).toHaveLength(1);
});

it("reports no service match without proving the design was never run", async () => {
  mount("runs", (url) => {
    if (url === designPath) return json({ ...designSummary, top_module: "fifo", head: null });
    if (url.startsWith(`${apiRoot}/runs?`)) return json(runPage([]));
    if (url === `${apiRoot}/designs?limit=100`) return json({ items: [designSummary, otherSummary] });
    throw new Error(`Unexpected request: ${url}`);
  });
  await screen.findByRole("heading", { name: "No runs" });
  expect(screen.getByRole("button", { name: "Physical design" })).toBeTruthy();
  expect(screen.getByRole("link", { name: "Open a task to start a run" }).getAttribute("href"))
    .toBe(`${pagePath}/tasks`);
});

it("discloses a page the service could not continue", async () => {
  mount("runs", (url) => {
    if (url === designPath) return json({ ...designSummary, top_module: "fifo", head: null });
    if (url.startsWith(`${apiRoot}/runs?`)) return json(runPage([run(runA)], { total: 140, complete: false }));
    if (url === `${apiRoot}/designs?limit=100`) return json({ items: [designSummary] });
    throw new Error(`Unexpected request: ${url}`);
  });
  expect(await screen.findByText(/without a continuation cursor/)).toBeTruthy();
  expect(screen.getByText("Showing 1 of 140 runs")).toBeTruthy();
});

it("shows the failed run read instead of an empty run list", async () => {
  mount("runs", (url, request) => {
    if (url === designPath) return json({ ...designSummary, top_module: "fifo", head: null });
    if (url.startsWith(`${apiRoot}/runs?`)) return json({ code: "INTERNAL", message: "index busy" }, 500);
    if (url === `${apiRoot}/designs?limit=100`) return json({ items: [designSummary] });
    throw new Error(`Unexpected request: ${request.method ?? "GET"} ${url}`);
  });
  await screen.findByText("Unified runs could not be loaded");
  expect(screen.queryByRole("heading", { name: "No runs" })).toBeNull();
  expect(screen.queryByText(/runs matching the current filters/)).toBeNull();
});

it("narrows the report index to this design on the server", async () => {
  const requests: string[] = [];
  mount("reports", (url) => {
    requests.push(url);
    if (url === designPath) return json({ ...designSummary, top_module: "fifo", head: null });
    if (url.startsWith(`${apiRoot}/reports?`)) {
      return json({ items: [{ run_id: runB, state: "FAILED", design_id: designId, design_revision_id: "a".repeat(32),
        workflow_id: "managed-simulation", workflow_version: 2, manifest_version: 4, manifest_checksum: `sha256:${"d".repeat(64)}`,
        created_at: "2026-12-01T10:00:00Z", finished_at: "2026-12-01T10:00:05Z", published_at: "2026-12-01T10:00:06Z",
        verification_plan_version: null }], next_cursor: null, has_more: false, count: 1, total: 1,
      filters: { states: [], design_id: designId, workflow_id: null, query: null, order: "newest", limit: 50 } });
    }
    if (url === `${apiRoot}/designs?limit=100`) return json({ items: [designSummary, otherSummary] });
    throw new Error(`Unexpected request: ${url}`);
  });
  await screen.findByRole("heading", { level: 1, name: "Reports" });
  expect(currentPage()).toEqual(["Reports"]);
  // 报告索引由 ReportsList 自己向服务端要，所以这里必须等首屏数据，而不是同步读。
  expect(await screen.findByText("1 / 1 reports")).toBeTruthy();
  const manifest = screen.getAllByRole("link").find((link) => (link.getAttribute("href") ?? "").includes(`reports/${runB}?manifest=4`));
  expect(manifest?.getAttribute("href")).toBe(`${root}/reports/${runB}?manifest=4&design=${designId}`);
  // 收窄必须发生在服务端：请求里带 design_id，而不是在最近 100 条里本地筛。
  expect(requests.some((url) => url.includes(`design_id=${designId}`))).toBe(true);
  expect(screen.getByRole("link", { name: "All Reports" }).getAttribute("href")).toBe(`${root}/reports`);
});

it("says no report was published without inferring a verdict from run state", async () => {
  mount("reports", (url) => {
    if (url === designPath) return json({ ...designSummary, top_module: "fifo", head: null });
    if (url.startsWith(`${apiRoot}/reports?`)) return json({ items: [], next_cursor: null, has_more: false, count: 0, total: 0,
      filters: { states: [], design_id: designId, workflow_id: null, query: null, order: "newest", limit: 50 } });
    if (url === `${apiRoot}/designs?limit=100`) return json({ items: [designSummary] });
    throw new Error(`Unexpected request: ${url}`);
  });
  await screen.findByRole("heading", { name: "No published reports" });
  expect(screen.queryByRole("table", { name: "Published reports" })).toBeNull();
});
