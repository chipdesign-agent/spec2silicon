/**
 * UD/runs 与 UD/reports：设计级 Run / Report 入口。
 *
 * 这两页复用 All Runs / All Reports 的同一数据源与同一套表格组件，只在浏览器里按设计收窄。
 * 服务端 `GET /runs` 只有 limit（上限 100）、没有 design 过滤，所以页面必须把「只看最近
 * 100 条」说出来；空表不能说成「这个设计从没跑过」。请求失败更不能落成空态。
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
const runOther = "3".repeat(32);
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

const overview = { designs: 2, revisions: 3, runs: 9, active_runs: 0, confirmed_passed: 4,
  confirmed_failed: 1, success_rate: 0.8, in_progress: [], recent_failures: [], recent_results: [] };

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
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
  const Element = page === "runs" ? DesignRunsPage : DesignReportsPage;
  render(<I18nProvider initialLang="en"><MemoryRouter initialEntries={[`${root}/designs/${designId}/${page}`]}>
    <Routes>
      <Route path={`${root}/designs/:designId/${page}`}
        element={<Element api={api} root={root} designId={designId} />} />
    </Routes>
  </MemoryRouter></I18nProvider>);
  return fetchImpl;
}

function currentPage() {
  const nav = screen.getByRole("navigation", { name: "Design sections" });
  return within(nav).getAllByRole("link")
    .filter((link) => link.getAttribute("aria-current") === "page").map((link) => link.textContent);
}

it("narrows the shared run table to this design and discloses the loaded window", async () => {
  mount("runs", (url) => {
    if (url === designPath) return json({ ...designSummary, top_module: "fifo", head: null });
    if (url === `${apiRoot}/runs?limit=100`) {
      return json([run(runA), run(runOther, { design_id: otherDesign }),
        run(runB, { state: "FAILED", manifest: { filename: "manifest.json", checksum: `sha256:${"d".repeat(64)}`, version: 4 } })]);
    }
    if (url === `${apiRoot}/designs?limit=100`) return json({ items: [designSummary, otherSummary] });
    throw new Error(`Unexpected request: ${url}`);
  });
  await screen.findByRole("heading", { level: 1, name: "Runs" });
  expect(currentPage()).toEqual(["Runs"]);
  expect(screen.getByText("fifo", { selector: ".design-shell-context code" })).toBeTruthy();
  expect(screen.getByText(/Filtered 2 of 3 loaded runs/)).toBeTruthy();
  expect(screen.getByText(/no server-side design filter yet/)).toBeTruthy();
  expect(screen.getByText(/100 most recent runs/)).toBeTruthy();
  expect(screen.getByText(/Showing 2 of 2 loaded runs/)).toBeTruthy();
  expect(screen.getByRole("link", { name: runA }).getAttribute("href")).toBe(`${root}/runs/${runA}`);
  expect(screen.getByRole("link", { name: runB }).getAttribute("href")).toBe(`${root}/runs/${runB}`);
  expect(screen.queryByText(runOther)).toBeNull();
  // 顶栏动作与窗口说明里各有一个 All Runs，两个都必须指向同一个全局入口。
  for (const link of screen.getAllByRole("link", { name: "All Runs" })) {
    expect(link.getAttribute("href")).toBe(`${root}/runs`);
  }
  expect(screen.getByRole("button", { name: "Refresh runs" })).toBeTruthy();
});

it("does not turn an empty loaded window into proof that the design was never run", async () => {
  mount("runs", (url) => {
    if (url === designPath) return json({ ...designSummary, top_module: "fifo", head: null });
    if (url === `${apiRoot}/runs?limit=100`) return json([run(runOther, { design_id: otherDesign })]);
    if (url === `${apiRoot}/designs?limit=100`) return json({ items: [designSummary, otherSummary] });
    throw new Error(`Unexpected request: ${url}`);
  });
  await screen.findByRole("heading", { name: "No run inside the loaded window" });
  expect(screen.getByText(/Filtered 0 of 1 loaded runs/)).toBeTruthy();
  expect(screen.getByText(/this is not proof that the design was never run/)).toBeTruthy();
  expect(screen.getByRole("link", { name: "Open a task to start a run" }).getAttribute("href"))
    .toBe(`${pagePath}/tasks`);
  expect(screen.queryByText(runOther)).toBeNull();
});

it("shows the failed run read instead of an empty run list", async () => {
  mount("runs", (url, request) => {
    if (url === designPath) return json({ ...designSummary, top_module: "fifo", head: null });
    if (url === `${apiRoot}/runs?limit=100`) return json({ code: "INTERNAL", message: "index busy" }, 500);
    if (url === `${apiRoot}/designs?limit=100`) return json({ items: [designSummary] });
    throw new Error(`Unexpected request: ${request.method ?? "GET"} ${url}`);
  });
  await screen.findByText("INTERNAL (500)");
  expect(screen.queryByRole("heading", { name: "No run inside the loaded window" })).toBeNull();
  expect(screen.queryByText(/Filtered \d+ of \d+ loaded runs/)).toBeNull();
});

it("lists only published manifests for this design on the reports page", async () => {
  mount("reports", (url) => {
    if (url === designPath) return json({ ...designSummary, top_module: "fifo", head: null });
    if (url === `${apiRoot}/runs?limit=100`) {
      return json([run(runA), run(runB, { manifest: { filename: "manifest.json", checksum: `sha256:${"d".repeat(64)}`, version: 4 } }),
        run(runOther, { design_id: otherDesign, manifest: { filename: "manifest.json", checksum: `sha256:${"e".repeat(64)}`, version: 2 } })]);
    }
    if (url === `${apiRoot}/overview`) {
      return json({ ...overview, recent_results: [run(runB), run(runOther, { design_id: otherDesign })] });
    }
    if (url === `${apiRoot}/designs?limit=100`) return json({ items: [designSummary, otherSummary] });
    throw new Error(`Unexpected request: ${url}`);
  });
  await screen.findByRole("heading", { level: 1, name: "Reports" });
  expect(currentPage()).toEqual(["Reports"]);
  expect(screen.getByText(/Filtered 2 of 3 loaded runs/)).toBeTruthy();
  expect(screen.getByText(/Showing 1 published reports from 2 loaded runs\./)).toBeTruthy();
  expect(screen.getByRole("link", { name: "Manifest v4" }).getAttribute("href"))
    .toBe(`${root}/reports/${runB}?manifest=4`);
  expect(screen.queryByText(runA)).toBeNull();
  expect(screen.queryByText(runOther)).toBeNull();
  expect(screen.getByRole("link", { name: "All Reports" }).getAttribute("href")).toBe(`${root}/reports`);
});

it("says no report was published without inferring a verdict from run state", async () => {
  mount("reports", (url) => {
    if (url === designPath) return json({ ...designSummary, top_module: "fifo", head: null });
    if (url === `${apiRoot}/runs?limit=100`) return json([run(runA, { state: "SUCCEEDED" })]);
    if (url === `${apiRoot}/overview`) return json(overview);
    if (url === `${apiRoot}/designs?limit=100`) return json({ items: [designSummary] });
    throw new Error(`Unexpected request: ${url}`);
  });
  await screen.findByRole("heading", { name: "No published reports" });
  expect(screen.getByText(/only after the service publishes an authoritative manifest/)).toBeTruthy();
  expect(screen.getByText(/No verdict is inferred from run state/)).toBeTruthy();
});
