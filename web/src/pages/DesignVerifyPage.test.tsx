/**
 * UD/tasks/:taskId/verify：提交前的固定输入预检页。
 *
 * 这一页最容易被做假的地方有三处：预检悄悄创建了 Run、旧 Plan 的「没有登记」被显示成
 * 请求失败、以及保护文件变了却还能原地钉输入。用例逐条把这些路堵死。
 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { expect, it, vi } from "vitest";

import { createEnterpriseClient } from "../api/enterprise";
import { I18nProvider } from "../i18n/I18nContext";
import { bindIdeVerification } from "../api/ideVerification";
import { DesignVerifyPage } from "./DesignVerifyPage";

const scope = { tenant: "tenant", project: "project", workspace: "main" };
const apiRoot = `/api/v3/workspaces/${scope.tenant}/${scope.project}/${scope.workspace}`;
const root = "/workspaces/tenant/project/main";
const designId = "d".repeat(32);
const taskId = "e".repeat(32);
const head = "b".repeat(32);
const planVersionId = "a".repeat(32);
const versionId = "7".repeat(32);
const profileId = "1".repeat(32);
const profileVersionId = "2".repeat(32);
const bindingUrl = `${apiRoot}/tasks/${taskId}/binding`;
const previewUrl = `${apiRoot}/designs/${designId}/verification-previews`;
const fullInputUrl = `${apiRoot}/tasks/${taskId}/plan-versions/${planVersionId}/full-input`;
const sum = (char: string) => `sha256:${char.repeat(64)}`;

const previewBody = {
  schema: 1, state: "blocked", task_id: taskId, design_id: designId,
  plan_version_id: planVersionId, plan_version: 4, plan_checksum: sum("3"),
  revision_id: head, input_digest: sum("4"), protected_digest: sum("5"), expected_tests: 7,
  stages: [
    { schema: 1, stage: "simulation", state: "ready", code: "OK", message: "verilator 5.024", backend: "local", provider_id: null, recipe: "cocotb-verilator", max_attempts: 2, nodes: ["simulation_1"] },
    { schema: 1, stage: "formal", state: "not_installed", code: "NOT_INSTALLED", message: "sby is not on PATH", backend: "provider", provider_id: "svb-1", recipe: "sby-z3", max_attempts: 1, nodes: [] },
    { schema: 1, stage: "agent_debug", state: "ready", code: "OK", message: "orchestration only", backend: "local", provider_id: null, recipe: "agent", max_attempts: 1, nodes: [] },
  ],
  resources: {
    requested: { cpus: 4, memory_mib: 8192, timeout_s: 1200 },
    approved: { cpus: 2, memory_mib: 2048, timeout_s: 600 },
    clamped: [{ field: "cpus", requested: 4, approved: 2, source: "workspace limit" }],
    accepted: false,
    limits: { cpus: { max: 2, source: "workspace" }, memory_mib: { max: 4096, source: "workspace" }, timeout_s: { max: 3600, source: "workspace" } },
    legacy: false,
  },
  assets: { state: "drifted", file_count: 3, expected_tests: 7, protected_digest: sum("6"), missing: ["tb_missing.sv"], changed: ["tb_extra.sv"], protected_changed: ["reference_model.py"] },
  workflow: { workflow_version_id: versionId, version: 2, checksum: sum("7"), dag_checksum: sum("8"), compiler_version: 7,
    stages: ["analysis", "lint", "simulation"], execution_stages: ["lint", "simulation"],
    nodes: [{ node_id: "lint_1", kind: "lint", stage: "lint" }, { node_id: "analysis_1", kind: "analysis", stage: null }] },
  profile: { profile_id: profileId, profile_name: "verilator-default", profile_version_id: profileVersionId, version: 3,
    simulator: "verilator", hdl_standard: "1800-2017", catalogue_profile_id: "verilator-cocotb", trace_format: "vcd",
    coverage: false, approved_stages: ["simulation"], local_runnable: true, availability: "available", checksum: sum("9") },
  blockers: [{ code: "PROTECTED_ASSET_DRIFT", message: "reference model changed after the plan was written", level: "error", stage: null, field: null }],
  warnings: [{ code: "SEED_NOT_FIXED", message: "no seed given, repeats are not reproducible", level: "warning", stage: "simulation", field: "seed" }],
  created_run: false,
};

const pinnedBody = {
  schema: 1, plan_binding_id: "3".repeat(32), task_id: taskId, plan_version_id: planVersionId,
  version: 4, checksum: sum("a"), created_by: "user:fixture", created_at: "2026-12-03T10:00:00Z",
  pin: {
    schema: 2, revision_id: head, workflow_version_id: versionId, simulator_profile_version_id: profileVersionId,
    top_module: "fifo", resources: { cpus: 2, memory_mib: 2048, timeout_s: 600 }, accept_clamp: false,
    seed: null, repeats: 1, providers: [{ stage: "simulation", backend: "local", provider_id: null, recipe: "cocotb-verilator", max_attempts: 2 }],
    assets: { files: [{ path: "tb_fifo.sv", role: "testbench", checksum: sum("b"), size_bytes: 120 }], expected_tests: 7, entry_file: null, notes: "" },
    agent: { enabled: false, max_generations: 0, max_iterations: 0, llm_calls_budget: 0, model_ref: null }, notes: "pinned earlier",
  },
};

function json(body: unknown, status = 200, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json", ...headers } });
}

type Overrides = (url: string, init: RequestInit) => Response | null;

function mount(options: { overrides?: Overrides; canManage?: boolean } = {}) {
  const canManage = options.canManage ?? true;
  const respond = (url: string, init: RequestInit): Response => {
    const method = init.method ?? "GET";
    const override = options.overrides?.(url, init);
    if (override) {
      return override;
    }
    if (url === bindingUrl) {
      return json({ schema: 1, task_id: taskId, design_id: designId, revision_id: head,
        plan_version_id: planVersionId, workflow_version_id: versionId, simulator_profile_id: profileId,
        binding_version: 3, checksum: sum("c"), updated_by: "user:fixture", updated_at: "2026-12-03T09:00:00Z" },
      200, { ETag: '"bind-3"' });
    }
    if (url.startsWith(`${apiRoot}/designs/${designId}/revisions/${head}`)) {
      return json({ schema: 1, revision_id: head, seq: 2, checksum: sum("d"), created_at: "2026-12-02T10:00:00Z",
        created_by: "user:fixture", message: "head", file_count: 4,
        source: { top_module: "fifo", rtl_files: [], assets: [
          { path: "tb_fifo.sv", role: "testbench", checksum: sum("b"), size_bytes: 120 },
          { path: "ref.py", role: "reference_model", checksum: sum("e"), size_bytes: 64 },
          { path: "mystery.v", role: "unknown_kind", checksum: sum("f"), size_bytes: 10 },
        ] } });
    }
    if (url.startsWith(`${apiRoot}/designs/${designId}/revisions`)) {
      return json({ schema: 1, items: [{ revision_id: head, seq: 2, checksum: sum("d"), created_at: "2026-12-02T10:00:00Z",
        created_by: "user:fixture", message: "head", file_count: 4, top_module: "fifo" }], next_cursor: null, has_more: false });
    }
    if (url.startsWith(`${apiRoot}/tasks/${taskId}/plan-versions?`) || url === `${apiRoot}/tasks/${taskId}/plan-versions`) {
      return json({ items: [{ plan_version_id: planVersionId, task_id: taskId, version: 4, checksum: sum("1"),
        message: "plan", created_by: "user:fixture", created_at: "2026-12-03T08:00:00Z", profile: "verilator",
        profile_version: 3, top_module: "fifo", assets: [], resources: { cpus: 2, memory_mib: 2048, timeout_s: 600 },
        accept_clamp: false }], total: 1 });
    }
    if (url.startsWith(`${apiRoot}/tasks/${taskId}/workflow/versions`)) {
      return json({ schema: 1, items: [{ schema: 1, workflow_version_id: versionId, task_id: taskId, design_id: designId,
        version: 2, checksum: sum("3"), dag_checksum: sum("8"), compiler_version: 7, message: "published",
        created_by: "user:fixture", created_at: "2026-12-02T10:00:00Z", node_count: 3, edge_count: 1 }],
      next_cursor: null, has_more: false });
    }
    if (url.startsWith(`${apiRoot}/simulator-profiles/${profileId}`)) {
      return json({ schema: 1, profile_id: profileId, display_name: "Verilator default", status: "active",
        availability: "available", default_version: 3, created_at: "2026-12-01T10:00:00Z", updated_at: "2026-12-02T10:00:00Z",
        default_version_view: { schema: 1, profile_version_id: profileVersionId, profile_id: profileId, version: 3,
          spec: { schema: 1, catalogue_profile_id: "verilator-cocotb", hdl_standard: "1800-2017", trace_format: "vcd",
            coverage: false, stages: ["simulation"], resources: { cpus: 2, memory_mib: 2048, timeout_s: 600 },
            provider_id: null, notes: "" }, checksum: sum("g"), created_by: "user:fixture", created_at: "2026-12-02T10:00:00Z",
          status: "active", is_default: true, validation: null } }, 200, { ETag: '"pv-3"' });
    }
    if (url === fullInputUrl && method === "GET") {
      return json({ code: "NOT_FOUND", message: "no schema-2 input registered for this plan version" }, 404);
    }
    if (url === previewUrl && method === "POST") return json(previewBody);
    if (url === fullInputUrl && method === "PUT") {
      return json({ schema: 1, created: false, binding: pinnedBody });
    }
    throw new Error(`unhandled ${method} ${url}`);
  };
  const fetchImpl = vi.fn<typeof fetch>(async (input, init = {}) => {
    const url = String(input);
    if (init.signal?.aborted) throw new DOMException("aborted", "AbortError");
    return respond(url, init);
  });
  const client = createEnterpriseClient({ fetchImpl });
  const ide = client.ide(scope);
  const vf = bindIdeVerification(ide.request, scope);
  render(<I18nProvider initialLang="en"><MemoryRouter initialEntries={[`${root}/designs/${designId}/tasks/${taskId}/verify`]}>
    <Routes>
      <Route path={`${root}/designs/:designId/tasks/:taskId/verify`} element={<DesignVerifyPage
        vf={vf} api={client.workspace(scope)} ide={ide} root={root} designId={designId} taskId={taskId} canManage={canManage} />} />
    </Routes>
  </MemoryRouter></I18nProvider>);
  const requests = () => fetchImpl.mock.calls.map((entry) => ({
    url: String(entry[0]),
    init: (entry[1] ?? {}) as RequestInit,
    headers: new Headers((entry[1] ?? {}).headers as Record<string, string>),
  }));
  const find = (method: string, url: string) => requests().find((entry) => (entry.init.method ?? "GET") === method && entry.url === url);
  return { fetchImpl, requests, find };
}

async function preflightRun() {
  await waitFor(() => expect(screen.getByRole("button", { name: "Run preflight" }).hasAttribute("disabled")).toBe(false));
  fireEvent.click(screen.getByRole("button", { name: "Run preflight" }));
  await waitFor(() => expect(screen.getByText(/created_run: false/)).toBeTruthy());
}

it("waits for an explicit preflight and reads its pointers from the binding", async () => {
  const { requests } = mount();
  await waitFor(() => expect(screen.getByText("Preflight not run")).toBeTruthy());
  expect(screen.queryByText(/created_run:/)).toBeNull();
  expect((await screen.findByRole("button", { name: "Pin full input" })).hasAttribute("disabled")).toBe(true);
  // 选择器跟随 binding：预检的对象必须就是运行会取的那组指针。
  await waitFor(() => expect((screen.getByLabelText("Design revision") as HTMLSelectElement).value).toBe(head));
  expect((screen.getByLabelText("Plan version") as HTMLSelectElement).value).toBe(planVersionId);
  await waitFor(() => expect(screen.getByText(/Verilator default/)).toBeTruthy());
  expect(screen.getByText(/default v3 · available/)).toBeTruthy();
  expect(requests().every((entry) => (entry.init.method ?? "GET") === "GET")).toBe(true);
});

it("calls the read-only preview endpoint with exactly the four documented fields", async () => {
  const { find } = mount();
  await preflightRun();
  await waitFor(() => expect(find("POST", previewUrl)).toBeTruthy());
  const posted = find("POST", previewUrl)!;
  expect(JSON.parse(String(posted.init.body))).toEqual({
    schema: 1, task_id: taskId, plan_version_id: planVersionId, design_revision_id: head,
  });
  // created_run 是反驳伪造的凭据，必须原样显示，且不染成「已创建」。
  const badge = screen.getByText(/created_run: false/);
  expect(badge.classList.contains("verify-created-run")).toBe(true);
  expect(badge.classList.contains("verify-created-run-bad")).toBe(false);
});

it("reports server stage verdicts verbatim, including what cannot run here", async () => {
  mount();
  await preflightRun();
  const row = (screen.getByText("formal").closest("tr") ?? document.createElement("tr"));
  expect(row.querySelector(".badge-not_installed")).toBeTruthy();
  expect(row.textContent).toContain("provider svb-1");
  expect(row.textContent).toContain("plan-level");
  expect(screen.getByText("sby is not on PATH")).toBeTruthy();
  // 编排阶段没有执行后端：它只能出现在报告里，不能进 Plan 的交付清单。
  expect(screen.getByText(/agent_debug: the plan accepts delivery backends for/)).toBeTruthy();
});

it("fails red on protected verification files that changed after the plan", async () => {
  mount();
  await preflightRun();
  const alert = screen.getByText(/a new plan version is required/);
  expect(alert.getAttribute("role")).toBe("alert");
  expect(alert.textContent).toContain("reference_model.py");
  expect(screen.getByText(/Protected changed: reference_model.py/)).toBeTruthy();
  const blockers = document.querySelector("ul.verify-blockers");
  expect(blockers?.getAttribute("role")).toBe("alert");
  expect(blockers?.textContent).toContain("reference model changed after the plan was written");
  expect(document.querySelector("p.verify-redline")).toBeTruthy();
  expect(screen.getByRole("button", { name: "Pin full input" }).hasAttribute("disabled")).toBe(true);
  expect(screen.queryByRole("link", { name: "Continue to Run" })).toBeNull();
});

it("lists the resource delta field by field with the clamp source", async () => {
  mount();
  await preflightRun();
  const cell = document.querySelector("td.verify-clamped");
  expect(cell?.textContent).toBe("2");
  expect(screen.getAllByText("workspace limit").length).toBeGreaterThan(0);
  expect(screen.getByText(/accept_clamp=false · limits/)).toBeTruthy();
});

it("names the pinned input as absent rather than failed when the plan predates schema 2", async () => {
  mount();
  await waitFor(() => expect(screen.getByText(/No schema-2 input is registered for this plan version yet/)).toBeTruthy());
  const alerts = Array.from(document.querySelectorAll("[role=alert]")).map((node) => node.textContent ?? "");
  expect(alerts.some((text) => text.includes("Pinned plan input"))).toBe(false);
});

it("shows the legacy plan projection without reconstructing a workflow graph", async () => {
  mount({ overrides: (url, init) => {
    if (url !== previewUrl || (init.method ?? "GET") !== "POST") return null;
    return json({ ...previewBody,
      revision_id: "",
      workflow: { legacy_workflow_profile: "verification-rtl@1", legacy_workflow_version: 1, legacy_top_module: "fifo" } });
  } });
  await preflightRun();
  expect(screen.getByText(/Nothing was reconstructed here/)).toBeTruthy();
  expect(screen.getAllByText("not fixed by this plan").length).toBeGreaterThan(0);
});

// The runner only accepts remote simulation. Missing local tools do not prevent pinning.
const localPreview = {
  ...previewBody,
  stages: previewBody.stages.map(stage => ({ ...stage, backend: "local", provider_id: null })),
  assets: { ...previewBody.assets, state: "intact", protected_changed: [], missing: [], changed: [] },
  blockers: [{ code: "NOT_INSTALLED", message: "sby is not on PATH", level: "error", stage: "formal", field: null }],
};

it("blocks unsupported remote formal delivery even with intact assets", async () => {
  const { requests } = mount({ overrides: url => url === previewUrl
    ? json({ ...localPreview, stages: previewBody.stages }) : null });
  await preflightRun();
  expect(screen.getByText(/Remote delivery is not available for formal/)).toBeTruthy();
  const submit = screen.getByRole("button", { name: "Pin full input" });
  expect(submit.hasAttribute("disabled")).toBe(true);
  fireEvent.click(submit);
  expect(requests().some(entry => entry.init.method === "PUT")).toBe(false);
});

it("pins intact inputs even when the tool environment is unavailable", async () => {
  const { find, requests } = mount({ overrides: url => url === previewUrl ? json(localPreview) : null });
  await preflightRun();
  fireEvent.change(screen.getByLabelText("Notes"), { target: { value: "reviewed with the team" } });
  // 预检没批准 simulation 之前不许钉：providers 只能来自服务端报告。
  const submit = screen.getByRole("button", { name: "Pin full input" });
  expect(submit.hasAttribute("disabled")).toBe(false);
  fireEvent.click(submit);
  await waitFor(() => expect(find("PUT", fullInputUrl)).toBeTruthy());
  const first = find("PUT", fullInputUrl)!;
  const key = first.headers.get("Idempotency-Key") ?? "";
  expect(key.length).toBeGreaterThan(8);
  const body = JSON.parse(String(first.init.body));
  expect(body.schema).toBe(2);
  expect(body.pin.revision_id).toBe(head);
  expect(body.pin.notes).toBe("reviewed with the team");
  expect(body.pin.providers.map((entry: { stage: string }) => entry.stage)).toEqual(["simulation", "formal"]);
  // 认不出的草稿资产只会被跳过，不会被编一个角色塞进 Plan。
  expect(body.pin.assets.files.map((entry: { path: string }) => entry.path)).toEqual(["ref.py", "tb_fifo.sv"]);
  await waitFor(() => expect(screen.getByText(/Replayed the existing pin/)).toBeTruthy());
  const writes = requests().filter((entry) => (entry.init.method ?? "GET") !== "GET");
  expect(writes).toHaveLength(2);
  await waitFor(() => expect(screen.getByRole("button", { name: "Pin again (replay)" }).hasAttribute("disabled")).toBe(false));
  fireEvent.click(screen.getByRole("button", { name: "Pin again (replay)" }));
  await waitFor(() => expect(requests().filter((entry) => entry.init.method === "PUT")).toHaveLength(2));
  const second = requests().filter((entry) => entry.init.method === "PUT")[1]!;
  expect(second.headers.get("Idempotency-Key")).toBe(key);
});

it("requires a preflight before the delivery backends can be pinned", async () => {
  mount();
  await waitFor(() => expect(screen.getByRole("button", { name: "Pin full input" })).toBeTruthy());
  expect(screen.getByText(/run a preflight first — the recipe names come from the server, never from this page/)).toBeTruthy();
  expect(screen.getByRole("button", { name: "Pin full input" }).hasAttribute("disabled")).toBe(true);
});

it("continues with the exact immutable task, plan and revision without submitting a Run", async () => {
  const { requests } = mount({ overrides: (url) => url === fullInputUrl ? json(pinnedBody) : null });
  const link = await screen.findByRole("link", { name: "Continue to Run" });
  const target = new URL(link.getAttribute("href")!, "http://localhost");
  expect(target.pathname).toBe(`${root}/designs/${designId}/verify`);
  expect(Object.fromEntries(target.searchParams)).toEqual({ task: taskId, plan: planVersionId, revision: head });
  expect(requests().every((entry) => (entry.init.method ?? "GET") === "GET")).toBe(true);
  await preflightRun();
  expect(screen.queryByRole("link", { name: "Continue to Run" })).toBeNull();
});

it("does not continue with a pin for a different Revision", async () => {
  mount({ overrides: (url) => url === fullInputUrl
    ? json({ ...pinnedBody, pin: { ...pinnedBody.pin, revision_id: "f".repeat(32) } }) : null });
  await screen.findByText(/This Plan pins a different Revision/);
  expect(screen.queryByRole("link", { name: "Continue to Run" })).toBeNull();
});

it("changes the idempotency key when a failed pin request is edited", async () => {
  const { requests } = mount({ overrides: (url, init) => {
    if (url === previewUrl) return json(localPreview);
    if (url === fullInputUrl && init.method === "PUT") return json({ code: "UNAVAILABLE", message: "storage unavailable" }, 503);
    return null;
  } });
  await preflightRun();
  const writes = () => requests().filter((entry) => entry.init.method === "PUT");
  fireEvent.click(screen.getByRole("button", { name: "Pin full input" }));
  await waitFor(() => expect(writes()).toHaveLength(1));
  await waitFor(() => expect(screen.getByRole("button", { name: "Pin full input" }).hasAttribute("disabled")).toBe(false));
  fireEvent.change(screen.getByLabelText("Notes"), { target: { value: "different input" } });
  fireEvent.click(screen.getByRole("button", { name: "Pin full input" }));
  await waitFor(() => expect(writes()).toHaveLength(2));
  expect(writes()[0]!.headers.get("Idempotency-Key")).not.toBe(writes()[1]!.headers.get("Idempotency-Key"));
});

it("gives a viewer the report but no way to pin inputs", async () => {
  const { requests } = mount({ canManage: false });
  await waitFor(() => expect(screen.getByText("Your role can read the preflight but cannot pin inputs.")).toBeTruthy());
  expect(screen.queryByRole("button", { name: "Pin full input" })).toBeNull();
  expect(requests().every((entry) => (entry.init.method ?? "GET") === "GET")).toBe(true);
});
