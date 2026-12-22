/**
 * UD/tasks 与 UD/tasks/:taskId：设计级 Verification Task 上下文。
 *
 * 这里承接的是旧 `?tab=verification` 的四条行为：建任务（带幂等键）、追加计划版本
 * （归一化相同则复用）、ETag 冲突时保留本地改动、viewer 只读且不发起任何写请求。
 * 迁移期间旧 tab 的用例仍保留在 WorkspaceFlow.test.tsx，两份覆盖都在。
 * 另外七态要求在这里落两条：请求失败不能被渲染成「没有任务」，找不到任务要说清是哪个 id。
 */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { expect, it, vi } from "vitest";

import { createEnterpriseClient } from "../api/enterprise";
import { I18nProvider } from "../i18n/I18nContext";
import { RECENT_DESIGN_KEY } from "../lib/workspaceLink";
import type { DesignDetail, LogicalRunView, VerificationPlanCreateRequest, VerificationPlanVersion, VerificationTaskView } from "../api/workspace";
import { DesignTaskDetailPage, DesignTasksPage } from "./DesignTasksPage";

const scope = { tenant: "tenant", project: "project", workspace: "main" };
const apiRoot = `/api/v3/workspaces/${scope.tenant}/${scope.project}/${scope.workspace}`;
const root = "/workspaces/tenant/project/main";
const designId = "d".repeat(32);
const taskId = "e".repeat(32);
const planId = "f".repeat(32);
const runId = "c".repeat(32);
const head = "b".repeat(32);
const designPath = `${apiRoot}/designs/${designId}`;
// 页面内部拼的是路由地址（root 开头），与 API 前缀不是一个东西，断言里不能混用。
const pagePath = `${root}/designs/${designId}`;
const tasksUrl = `${designPath}/tasks?limit=100&include_archived=true`;
const plansUrl = `${apiRoot}/tasks/${taskId}/plan-versions`;
const taskRunsUrl = `${apiRoot}/tasks/${taskId}/runs?limit=100`;
const profilesUrl = `${apiRoot}/workflow-profiles`;
const resources = { cpus: 1, memory_mib: 1024, timeout_s: 60 };
const profiles = { items: [{ workflow_id: "managed-simulation", version: 2,
  stages: [{ stage_id: "simulation", kind: "simulation" }], edges: [] }], default_resources: resources };

const designView: DesignDetail = { design_id: designId, display_name: "FIFO", design_key: "fifo",
  top_module: "fifo", head_revision_id: head, head_seq: 2, draft_version: 0, head: null };

const runView: LogicalRunView = { run_id: runId, scope, design_id: designId, design_revision_id: head,
  snapshot_hash: `sha256:${"a".repeat(64)}`, binding_checksum: `sha256:${"b".repeat(64)}`,
  workflow_id: "managed-simulation", workflow_version: 2, workflow_sha256: `sha256:${"c".repeat(64)}`,
  spec: { runtime_profile: "managed-simulation", runtime_profile_version: 2,
    requested_resources: resources, approved_resources: resources },
  state: "SUCCEEDED", generation: 1, created_at: "2026-12-01T10:00:00Z", finished_at: null, manifest: null };

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

function task(overrides: Partial<VerificationTaskView> = {}): VerificationTaskView {
  return { task_id: taskId, design_id: designId, task_key: "fifo-regression", name: "FIFO regression",
    description: "Regression context", status: "open", version: 1, checksum: `sha256:${"e".repeat(64)}`,
    created_by: "user:fixture", created_at: "2026-11-23T10:00:00Z", updated_by: "user:fixture",
    updated_at: "2026-11-23T10:00:00Z", latest_plan_version_id: null, latest_plan_version: null,
    run_count: 0, latest_run_id: null, latest_run_state: null, latest_run_href: null, ...overrides };
}

function plan(version = 1): VerificationPlanVersion {
  return { plan_version_id: version === 1 ? planId : "0".repeat(32), task_id: taskId, version,
    profile: "managed-simulation", profile_version: 2, resources, top_module: null, accept_clamp: false,
    checksum: `sha256:${"f".repeat(64)}`, message: `Plan ${version}`,
    created_by: "user:fixture", created_at: "2026-11-23T10:00:00Z" };
}

/** suffix 直接跟在 `/designs/:designId` 后面，便于同时覆盖列表页与任务详情页的深链。 */
function mount(suffix: string, handler: (url: string, request: RequestInit) => Response, canManage = true) {
  const fetchImpl = vi.fn<typeof fetch>(async (input, init = {}) => {
    const url = String(input);
    expect(url.startsWith("/api/v3/")).toBe(true);
    if (init.signal?.aborted) throw new DOMException("aborted", "AbortError");
    return handler(url, init);
  });
  const api = createEnterpriseClient({ fetchImpl }).workspace(scope);
  render(<I18nProvider initialLang="en"><MemoryRouter initialEntries={[`${root}/designs/${designId}${suffix}`]}>
    <Routes>
      <Route path={`${root}/designs/:designId/tasks`}
        element={<DesignTasksPage api={api} root={root} designId={designId} canManage={canManage} />} />
      <Route path={`${root}/designs/:designId/tasks/:taskId`} element={<DesignTaskDetailPage api={api}
        root={root} designId={designId} taskId={taskId} canManage={canManage} />} />
    </Routes>
  </MemoryRouter></I18nProvider>);
  return fetchImpl;
}

function currentPage() {
  const nav = screen.getByRole("navigation", { name: "Design sections" });
  return within(nav).getAllByRole("link")
    .filter((link) => link.getAttribute("aria-current") === "page").map((link) => link.textContent);
}

it("offers direct verification from the task list", async () => {
  mount("/tasks", (url) => url === designPath ? json(designView) : json({ items: [], total: 0 }));
  const verification = await screen.findByRole("link", { name: "Run verification" });
  expect(verification.getAttribute("href")).toBe(`${root}/designs/${designId}/verify`);
});

it("lists the design tasks with their real plan and run references", async () => {
  const row = task({ latest_plan_version_id: planId, latest_plan_version: 3, run_count: 4,
    latest_run_id: runId, latest_run_state: "SUCCEEDED" });
  mount("/tasks", (url) => {
    if (url === designPath) return json(designView);
    if (url === tasksUrl) return json({ items: [row], total: 7 });
    throw new Error(`Unexpected request: ${url}`);
  });
  const title = await screen.findByRole("heading", { level: 1, name: "Tasks" });
  expect(title).toBeTruthy();
  expect(currentPage()).toEqual(["Tasks"]);
  expect(screen.getByText("FIFO")).toBeTruthy();
  const list = screen.getByRole("table", { name: "Tasks in this design (1 of 7)" });
  const cells = within(list).getAllByRole("cell");
  expect(cells[1]?.textContent).toBe("open");
  expect(cells[5]?.textContent).toContain("SUCCEEDED");
  expect(screen.getByText("Tasks in this design (1 of 7)")).toBeTruthy();
  expect(screen.getByRole("link", { name: "FIFO regression" }).getAttribute("href"))
    .toBe(`${pagePath}/tasks/${taskId}`);
  expect(screen.getByText("fifo-regression")).toBeTruthy();
  expect(screen.getByRole("link", { name: "v3" }).getAttribute("href"))
    .toBe(`${pagePath}/tasks/${taskId}?plan=${planId}`);
  expect(screen.getByRole("link", { name: runId }).getAttribute("href")).toBe(`${root}/runs/${runId}`);
  expect(screen.getByText(/· SUCCEEDED/)).toBeTruthy();
  expect(screen.getByText("4")).toBeTruthy();
  expect(screen.getByRole("button", { name: "Refresh tasks" })).toBeTruthy();
  expect(screen.getByText("Showing 1 of 7 tasks.")).toBeTruthy();
});

it("creates a task with an idempotency key and then shows it in the list", async () => {
  let items: VerificationTaskView[] = [];
  const writes: { key: string | null; body: unknown }[] = [];
  mount("/tasks", (url, request) => {
    const method = request.method ?? "GET";
    if (url === designPath) return json(designView);
    if (url === tasksUrl && method === "GET") return json({ items, total: items.length });
    if (url === `${designPath}/tasks` && method === "POST") {
      writes.push({ key: new Headers(request.headers).get("Idempotency-Key"), body: JSON.parse(String(request.body)) });
      items = [task()];
      return json({ task: items[0], initial_plan: null }, 201);
    }
    throw new Error(`Unexpected request: ${method} ${url}`);
  });
  await screen.findByText("No verification tasks");
  expect(screen.queryByLabelText("Task key")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "New task" }));
  fireEvent.change(screen.getByLabelText("Task key"), { target: { value: "fifo-regression" } });
  fireEvent.change(screen.getByLabelText("Task name"), { target: { value: "FIFO regression" } });
  fireEvent.change(screen.getByLabelText("Description"), { target: { value: "Regression context" } });
  fireEvent.click(screen.getByRole("button", { name: "Create task" }));
  await screen.findByText("Created task FIFO regression (fifo-regression).");
  expect(writes).toHaveLength(1);
  expect(writes[0]?.key).toBeTruthy();
  expect(writes[0]?.body).toEqual({ task_key: "fifo-regression", name: "FIFO regression", description: "Regression context" });
  await screen.findByRole("link", { name: "FIFO regression" });
  expect(screen.queryByText("No verification tasks")).toBeNull();
});

it("appends plan versions and reuses an identical normalized plan on the task page", async () => {
  let current = task();
  const plans: VerificationPlanVersion[] = [];
  const writes: { key: string | null; body: VerificationPlanCreateRequest }[] = [];
  mount(`/tasks/${taskId}`, (url, request) => {
    const method = request.method ?? "GET";
    if (url === designPath) return json(designView);
    if (url === `${designPath}/tasks/${taskId}` && method === "GET") return json(current);
    if (url === plansUrl && method === "GET") return json({ items: plans, total: plans.length });
    if (url === taskRunsUrl) return json([]);
    if (url === profilesUrl) return json(profiles);
    if (url === plansUrl && method === "POST") {
      const body = JSON.parse(String(request.body)) as VerificationPlanCreateRequest;
      writes.push({ key: new Headers(request.headers).get("Idempotency-Key"), body });
      const existing = plans.find((item) => item.profile === body.profile && item.profile_version === body.profile_version
        && JSON.stringify(item.resources) === JSON.stringify(body.resources) && item.top_module === body.top_module
        && item.accept_clamp === body.accept_clamp);
      if (existing) return json({ plan: existing, created: false });
      const created = { ...plan(plans.length + 1), resources: body.resources, top_module: body.top_module,
        accept_clamp: body.accept_clamp, message: body.message };
      plans.push(created);
      current = { ...current, latest_plan_version_id: created.plan_version_id, latest_plan_version: created.version };
      return json({ plan: created, created: true }, 201);
    }
    throw new Error(`Unexpected request: ${method} ${url}`);
  });
  async function selectedPlan(version: number, id: string) {
    const button = await screen.findByRole("button", { name: new RegExp("^Plan v" + version + " "), pressed: true });
    expect(button.textContent).toContain("managed-simulation@2");
    expect(screen.getByText(id, { selector: "code" })).toBeTruthy();
  }
  await screen.findByDisplayValue("FIFO regression");
  await screen.findByText("No plan versions");
  fireEvent.click(await screen.findByText("New plan version"));
  expect(screen.getByRole("link", { name: "← All tasks" }).getAttribute("href")).toBe(`${pagePath}/tasks`);
  // 资源上限来自 workflow profile，必须等它到位再改配置：否则提交按钮还是 disabled。
  await screen.findByLabelText("CPUs");
  expect(screen.getByRole("option", { name: "managed-simulation@2" })).toBeTruthy();
  expect((screen.getByRole("button", { name: "Create plan version" }) as HTMLButtonElement).disabled).toBe(false);
  fireEvent.change(screen.getByLabelText("CPUs"), { target: { value: "2" } });
  fireEvent.change(screen.getByLabelText("Top module override"), { target: { value: "" } });
  fireEvent.change(screen.getByLabelText("Plan message"), { target: { value: "baseline" } });
  fireEvent.click(screen.getByRole("button", { name: "Create plan version" }));
  await screen.findByText("Created Plan v1.");
  // 提交后还要等 plans.refresh() 回读：选中项与资源表单都从那一次读取里重算。
  await selectedPlan(1, planId);
  fireEvent.change(screen.getByLabelText("Plan message"), { target: { value: "same normalized content" } });
  fireEvent.click(screen.getByRole("button", { name: "Create plan version" }));
  await screen.findByText("Reused identical Plan v1.");
  await selectedPlan(1, planId);
  fireEvent.change(screen.getByLabelText("CPUs"), { target: { value: "3" } });
  fireEvent.click(screen.getByRole("button", { name: "Create plan version" }));
  await screen.findByText("Created Plan v2.");
  await selectedPlan(2, plans[1]!.plan_version_id);
  expect(writes.map((write) => write.key)).toEqual([expect.any(String), expect.any(String), expect.any(String)]);
  expect(writes[0]?.body).toMatchObject({ profile: "managed-simulation", profile_version: 2, top_module: null,
    resources: { cpus: 2, memory_mib: 1024, timeout_s: 60 }, accept_clamp: false, message: "baseline" });
  expect(writes[1]?.body).toMatchObject({ message: "same normalized content", resources: { cpus: 2 } });
  expect(writes[2]?.body).toMatchObject({ resources: { cpus: 3 } });
  expect(plans).toHaveLength(2);
  expect(screen.getByRole("link", { name: /New run from this task/ }).getAttribute("href"))
    .toContain(`${pagePath}/run?task=${taskId}`);
});

it("keeps local task edits when the server task version already changed", async () => {
  let current = task();
  let patches = 0;
  mount(`/tasks/${taskId}`, (url, request) => {
    const method = request.method ?? "GET";
    if (url === designPath) return json(designView);
    if (url === tasksUrl) return json({ items: [current], total: 1 });
    if (url === plansUrl) return json({ items: [], total: 0 });
    if (url === taskRunsUrl) return json([]);
    if (url === profilesUrl) return json(profiles);
    if (url === `${designPath}/tasks/${taskId}` && method === "GET") return json(current);
    if (url === `${designPath}/tasks/${taskId}` && method === "PATCH") {
      patches += 1;
      expect(new Headers(request.headers).get("If-Match")).toBe(`"${current.version}"`);
      if (patches === 1) {
        current = { ...current, version: 2 };
        return json({ code: "CONFLICT", message: "task changed" }, 409);
      }
      current = { ...current, ...JSON.parse(String(request.body)) as Partial<VerificationTaskView>, version: 3 };
      return json(current);
    }
    throw new Error(`Unexpected request: ${method} ${url}`);
  });
  fireEvent.click(await screen.findByText("Edit task"));
  const name = await screen.findByDisplayValue("FIFO regression") as HTMLInputElement;
  fireEvent.change(name, { target: { value: "Local rename" } });
  fireEvent.click(screen.getByRole("button", { name: "Archive task" }));
  await screen.findByText("Task ETag conflict");
  expect(name.value).toBe("Local rename");
  expect(patches).toBe(1);
  fireEvent.click(screen.getByRole("button", { name: "Reload task" }));
  await waitFor(() => expect(name.value).toBe("FIFO regression"));
  fireEvent.click(screen.getByRole("button", { name: "Archive task" }));
  await screen.findByText("archived", { selector: ".task-status" });
  expect(screen.getByRole("heading", { name: "Plan versions" })).toBeTruthy();
  expect(screen.queryByText("New plan version")).toBeNull();
  expect(patches).toBe(2);
  expect((screen.getByLabelText("Task status") as HTMLSelectElement).value).toBe("archived");
});

it("keeps plans readable for a viewer without issuing a single write", async () => {
  const row = task({ latest_plan_version_id: planId, latest_plan_version: 1, run_count: 1,
    latest_run_id: runId, latest_run_state: "SUCCEEDED" });
  const boundRun = { ...runView, verification_task_id: taskId, verification_plan_version_id: planId,
    verification_plan_version: 1, verification_plan_checksum: plan().checksum };
  const fetchImpl = mount(`/tasks/${taskId}?plan=${planId}`, (url) => {
    if (url === `${designPath}/tasks/${taskId}`) return json(row);
    if (url === designPath) return json(designView);
    if (url === tasksUrl) return json({ items: [row], total: 1 });
    if (url === plansUrl) return json({ items: [plan()], total: 1 });
    if (url === taskRunsUrl) return json([boundRun]);
    if (url === profilesUrl) return json(profiles);
    throw new Error(`Unexpected request: ${url}`);
  }, false);
  await screen.findByRole("heading", { name: "Plan versions" });
  await screen.findByRole("button", { name: /^Plan v1 /, pressed: true });
  expect(screen.getByText(planId, { selector: "code" })).toBeTruthy();
  expect(screen.getByRole("heading", { level: 1, name: "FIFO regression" })).toBeTruthy();
  expect(screen.getByText("Regression context", { selector: ".verification-task-detail > p" })).toBeTruthy();
  expect(screen.queryByText(/is unavailable in this task/)).toBeNull();
  expect(screen.queryByRole("button", { name: "Save task changes" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Create plan version" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Archive task" })).toBeNull();
  expect(screen.queryByRole("link", { name: /New run from this task/ })).toBeNull();
  // 详情页会把 latest run 同时列在「Latest run」与「Task runs」里，两处都只能指向同一个运行。
  const runLinks = screen.getAllByRole("link", { name: runId });
  expect(runLinks.length).toBeGreaterThan(0);
  for (const link of runLinks) expect(link.getAttribute("href")).toBe(`${root}/runs/${runId}`);
  fireEvent.click(screen.getByRole("link", { name: "← All tasks" }));
  await screen.findByRole("link", { name: "FIFO regression" });
  expect(screen.queryByRole("button", { name: "New task" })).toBeNull();
  expect(screen.queryByRole("link", { name: "Run verification" })).toBeNull();
  expect(screen.queryByRole("heading", { name: "Create verification task" })).toBeNull();
  expect(fetchImpl.mock.calls
    .some(([, init]) => ["POST", "PUT", "PATCH", "DELETE"].includes(init?.method ?? "GET"))).toBe(false);
});

it("reports a denied task read instead of showing an empty task list", async () => {
  mount("/tasks", (url, request) => {
    if (url === designPath) return json(designView);
    if (url === tasksUrl) return json({ code: "FORBIDDEN", message: "no read scope" }, 403);
    throw new Error(`Unexpected request: ${request.method ?? "GET"} ${url}`);
  });
  await screen.findByText("You do not have permission to read this resource.");
  expect(screen.queryByText("No verification tasks")).toBeNull();
  expect(screen.queryByText(/Tasks in this design/)).toBeNull();
});

it("drops the dead section links and the stale memory when the design is gone", async () => {
  // 记忆里存的就是这个即将 404 的设计 —— 真实场景是换了一套后端数据后残留的深链。
  window.localStorage.setItem(RECENT_DESIGN_KEY, JSON.stringify({ scope, designId }));
  mount("/tasks", (url) => {
    if (url === designPath) return json({ code: "NOT_FOUND", message: "no such design" }, 404);
    throw new Error(`Unexpected request: ${url}`);
  });
  await screen.findByRole("heading", { name: "Design is not available" });
  expect(screen.getByRole("heading", { level: 1, name: "Tasks" })).toBeTruthy();
  // 八个分区链接全带着同一个失效 id，留着就是让用户一次次撞同一个 404；回落入口必须还在。
  expect(screen.queryByRole("navigation", { name: "Design sections" })).toBeNull();
  expect(screen.getByRole("link", { name: "← Designs" })).toBeTruthy();
  expect(screen.getByText(/not available in the current workspace/)).toBeTruthy();
  await waitFor(() => expect(window.localStorage.getItem(RECENT_DESIGN_KEY)).toBeNull());
  expect(screen.queryByText(/top module/)).toBeNull();
});

it("names the missing task instead of rendering an empty detail panel", async () => {
  mount(`/tasks/${taskId}`, (url) => {
    if (url === designPath) return json(designView);
    if (url === `${designPath}/tasks/${taskId}`) return json({ code: "RESOURCE_NOT_FOUND", message: "Missing task" }, 404);
    throw new Error(`Unexpected request: ${url}`);
  });
  await screen.findByRole("alert");
  expect(screen.getByText(/is unavailable in this design/)).toBeTruthy();
  expect(screen.getByText(taskId)).toBeTruthy();
  expect(screen.queryByRole("heading", { name: "Plan versions" })).toBeNull();
});
