/**
 * UD/tasks/:taskId/workflow：验证工作流画布页。
 *
 * 这里要钉住的是「图数据只能从服务端来回」这三件事：
 * 保存走草稿 head 的 If-Match、发布正文里永远没有 graph、dirty 时禁止发布；
 * 另外刷新不能吞掉未保存的编辑，环境未就绪与结构错误在界面上必须分栏。
 */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { expect, it, vi } from "vitest";

import { createEnterpriseClient } from "../api/enterprise";
import { I18nProvider } from "../i18n/I18nContext";
import type { IdeWorkflowCapability, IdeWorkflowGraph, IdeWorkflowVersion, IdeWorkflowVersionSummary } from "../api/ideVerification";
import { bindIdeVerification } from "../api/ideVerification";
import { DesignWorkflowPage } from "./DesignWorkflowPage";

const scope = { tenant: "tenant", project: "project", workspace: "main" };
const apiRoot = `/api/v3/workspaces/${scope.tenant}/${scope.project}/${scope.workspace}`;
const root = "/workspaces/tenant/project/main";
const designId = "d".repeat(32);
const taskId = "e".repeat(32);
const head = "b".repeat(32);
const taskRoot = `${apiRoot}/tasks/${taskId}`;
const draftUrl = `${taskRoot}/workflow/draft`;
const validateUrl = `${taskRoot}/workflow/validate`;
const versionsUrl = `${taskRoot}/workflow/versions`;
const bindingUrl = `${taskRoot}/binding`;
const capabilitiesUrl = `${taskRoot}/workflow/capabilities`;
const versionId = "7".repeat(32);
const runId = "f".repeat(32);
const sum = (char: string) => `sha256:${char.repeat(64)}`;

const lintCap: IdeWorkflowCapability = {
  kind: "lint", display: "Lint", inputs: [{ port: "rtl", artifact_type: "rtl_bundle", required: true }],
  outputs: [{ port: "report", artifact_type: "lint_report" }], execution_stage: "lint", verdict_source: true,
  requires_approval: false, requires_simulation_evidence: false, consumes_revision: true,
  readiness: "ready", config_schema: { properties: { fatal: { type: "boolean", default: true } } },
};
const simulationCap: IdeWorkflowCapability = {
  kind: "simulation", display: "Simulation",
  inputs: [{ port: "rtl", artifact_type: "rtl_bundle", required: true }],
  outputs: [{ port: "results", artifact_type: "test_results" }], execution_stage: "simulation",
  verdict_source: true, requires_approval: false, requires_simulation_evidence: false,
  consumes_revision: true, readiness: "unknown", config_schema: {},
};
const analysisCap: IdeWorkflowCapability = {
  kind: "analysis", display: "RTL analysis", inputs: [],
  outputs: [{ port: "rtl", artifact_type: "rtl_bundle" }], execution_stage: "analysis",
  verdict_source: false, requires_approval: false, requires_simulation_evidence: false,
  consumes_revision: true, readiness: "not_ready", config_schema: {},
};
const catalogue = { schema: 1, items: [analysisCap, lintCap, simulationCap], compiler_version: 7 };

const draftGraph: IdeWorkflowGraph = {
  schema: 1,
  nodes: [
    { id: "analysis_1", kind: "analysis", label: "Read RTL", gate: "all", config: {}, position: { x: 40, y: 40 } },
    { id: "lint_1", kind: "lint", label: "Lint", gate: "all", config: { fatal: true }, position: { x: 320, y: 40 } },
  ],
  data_edges: [{ source: "analysis_1", from: "rtl", target: "lint_1", to: "rtl" }],
  control_edges: [],
};

const simulationNode = { id: "simulation_1", kind: "simulation" as const, label: "Simulate", gate: "all" as const, config: {}, position: { x: 600, y: 40 } };

function draftBody(version: number, graph: IdeWorkflowGraph | null = draftGraph) {
  return {
    schema: 1, task_id: taskId, design_id: designId, version, checksum: sum(String(version)),
    semantic_checksum: sum("9"), base_version: version, graph, message: "seeded",
    updated_by: "user:fixture", updated_at: "2026-12-01T10:00:00Z", validation: null,
  };
}

const versionSummary: IdeWorkflowVersionSummary = {
  schema: 1, workflow_version_id: versionId, task_id: taskId, design_id: designId,
  version: 2, checksum: sum("3"), dag_checksum: sum("4"), compiler_version: 7, message: "published",
  created_by: "user:fixture", created_at: "2026-12-02T10:00:00Z", node_count: 3, edge_count: 1,
};

const published: IdeWorkflowVersion = {
  ...versionSummary,
  graph: { ...draftGraph, nodes: [...draftGraph.nodes, simulationNode] },
  stages: ["analysis", "lint", "simulation"],
};

const bindingBody = {
  schema: 1, task_id: taskId, design_id: designId, revision_id: head, plan_version_id: null,
  workflow_version_id: versionId, simulator_profile_id: null, binding_version: 1, checksum: sum("5"),
  updated_by: "user:fixture", updated_at: "2026-12-02T10:00:00Z",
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
    if (url === capabilitiesUrl) return json(catalogue);
    if (url === draftUrl && method === "GET") return json(draftBody(4), 200, { ETag: '"draft-4"' });
    if (url === draftUrl && method === "PUT") return json(draftBody(5), 200, { ETag: '"draft-5"' });
    if (url.startsWith(versionsUrl) && method === "GET" && !url.includes("/versions/")) {
      return json({ schema: 1, items: [versionSummary], next_cursor: null, has_more: false });
    }
    if (url.startsWith(`${versionsUrl}/`)) return json(published);
    if (url === bindingUrl && method === "GET") return json(bindingBody, 200, { ETag: '"bind-1"' });
    if (url === bindingUrl && method === "PUT") return json(bindingBody, 200, { ETag: '"bind-2"' });
    if (url.startsWith(`${apiRoot}/designs/${designId}/revisions`)) {
      return json({ schema: 1, items: [{ revision_id: head, seq: 2, checksum: sum("6"), created_at: "2026-12-01T10:00:00Z",
        created_by: "user:fixture", message: "head", file_count: 3, top_module: "fifo" }], next_cursor: null, has_more: false });
    }
    if (url.startsWith(`${apiRoot}/tasks/${taskId}/plan-versions`)) return json({ items: [], total: 0 });
    if (url.startsWith(`${apiRoot}/simulator-profiles`)) return json({ schema: 1, items: [], next_cursor: null, has_more: false });
    if (url.startsWith(`${apiRoot}/tasks/${taskId}/runs`)) {
      return json([{ run_id: runId, design_id: designId, state: "succeeded", created_at: "2026-12-02T11:00:00Z" }]);
    }
    if (url === `${apiRoot}/runs/${runId}`) {
      return json({ run: { run_id: runId, state: "succeeded" }, stages: [
        { stage_id: "lint_1", kind: "lint", state: "passed", reason: null, job_id: null },
        { stage_id: "coverage_1", kind: "coverage", state: "blocked", reason: "not_activated", job_id: null },
      ], workflow: { workflow_id: "wf", version: 2, stages: [], edges: [] } });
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
  // 复用同一套传输层：认证、错误体解析与真实页面完全一致。
  const vf = bindIdeVerification(ide.request, scope);
  render(<I18nProvider initialLang="en"><MemoryRouter initialEntries={[`${root}/designs/${designId}/tasks/${taskId}/workflow`]}>
    <Routes>
      <Route path={`${root}/designs/:designId/tasks/:taskId/workflow`} element={<DesignWorkflowPage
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

function consoleLines(): string[] {
  return Array.from(document.querySelectorAll("ol.workflow-console-log > li")).map((node) => node.textContent ?? "");
}

async function canvasReady() {
  await waitFor(() => expect(document.querySelectorAll("g.workflow-node")).toHaveLength(2));
}

it("draws the saved draft and offers only the node kinds the server catalogue returned", async () => {
  mount();
  await canvasReady();
  expect(screen.getByText("Node library")).toBeTruthy();
  expect(screen.getByRole("button", { name: "Add Lint" })).toBeTruthy();
  expect(screen.getByRole("button", { name: "Add RTL analysis" })).toBeTruthy();
  expect(screen.getByRole("button", { name: "Add Simulation" })).toBeTruthy();
  expect(screen.getByText(/2 node\(s\), 1 data edge\(s\), 0 control edge\(s\)/)).toBeTruthy();
  // readiness 直接来自服务端探测：unknown 不能显示成可用。
  expect(within(screen.getAllByText("RTL analysis")[0]?.closest("article") as HTMLElement)
    .getByText("not ready").classList.contains("badge-not_ready")).toBe(true);
});

it("starts clean so an untouched canvas cannot trigger a write", async () => {
  const { requests } = mount();
  await canvasReady();
  expect(screen.getByText(/Canvas matches the saved draft/)).toBeTruthy();
  expect(screen.getByRole("button", { name: "Save draft" }).hasAttribute("disabled")).toBe(true);
  expect(screen.getByRole("button", { name: "Publish version" }).hasAttribute("disabled")).toBe(false);
  expect(requests().every((entry) => (entry.init.method ?? "GET") === "GET")).toBe(true);
});

it("marks the canvas dirty and sends the draft ETag on save", async () => {
  const saved = draftBody(5, { ...draftGraph, nodes: [...draftGraph.nodes, { ...simulationNode, label: "Simulation" }] });
  const { find } = mount({ overrides: (url, init) => {
    if (url === draftUrl && (init.method ?? "GET") === "PUT") return json(saved, 200, { ETag: '"draft-5"' });
    return null;
  } });
  await canvasReady();
  fireEvent.click(screen.getByRole("button", { name: "Add Simulation" }));
  expect(screen.getByText(/Unsaved local edits/)).toBeTruthy();
  const save = screen.getByRole("button", { name: "Save draft" });
  expect(save.hasAttribute("disabled")).toBe(false);
  // 有未保存改动时发布必须被挡住：发布会读服务端 head，用户看到的图并不是发出去的图。
  expect(screen.getByRole("button", { name: "Publish version" }).hasAttribute("disabled")).toBe(true);
  fireEvent.click(save);
  await waitFor(() => expect(find("PUT", draftUrl)).toBeTruthy());
  const written = find("PUT", draftUrl)!;
  expect(written.headers.get("If-Match")).toBe('"draft-4"');
  expect(JSON.parse(String(written.init.body)).graph.nodes).toHaveLength(3);
  await waitFor(() => expect(consoleLines().some((line) => line.includes("Saved draft v5"))).toBe(true));
  expect(screen.getByText(/Canvas matches the saved draft/)).toBeTruthy();
});

it("publishes without ever carrying a graph of its own", async () => {
  const { find } = mount({ overrides: (url, init) => {
    if (url === versionsUrl && (init.method ?? "GET") === "POST") return json({ schema: 1, created: true,
      version: published, validation: { schema: 1, valid: true, errors: [], warnings: [], blocked: [],
        node_count: 3, edge_count: 1, dag_checksum: sum("4"), batches: [], compiler_version: 7 } });
    return null;
  } });
  await canvasReady();
  fireEvent.click(screen.getByRole("button", { name: "Publish version" }));
  await waitFor(() => expect(find("POST", versionsUrl)).toBeTruthy());
  const posted = find("POST", versionsUrl)!;
  expect(posted.headers.get("If-Match")).toBe('"draft-4"');
  expect(Object.keys(JSON.parse(String(posted.init.body))).sort()).toEqual(["message", "schema"]);
  await waitFor(() => expect(consoleLines().some((line) => line.includes("Workflow v2 published"))).toBe(true));
});

it("asks the server to validate and splits structural errors from environment blocks", async () => {
  const { find } = mount({ overrides: (url) => {
    if (url !== validateUrl) return null;
    return json({ schema: 1, valid: false,
      errors: [{ code: "graph_cycle", level: "error", message: "simulation waits on lint", node_id: "lint_1", field: null }],
      warnings: [{ code: "node_unused", level: "warning", message: "analysis feeds nothing else", node_id: "analysis_1", field: null }],
      blocked: [{ node_id: "analysis_1", kind: "analysis", reason: "not_ready", message: "Verilator is not installed" }],
      node_count: 2, edge_count: 1, dag_checksum: null, batches: [], compiler_version: 7 });
  } });
  await canvasReady();
  fireEvent.click(screen.getByRole("button", { name: "Validate" }));
  await waitFor(() => expect(find("POST", validateUrl)).toBeTruthy());
  expect(JSON.parse(String(find("POST", validateUrl)!.init.body)).graph).toBeNull();
  const finding = await screen.findByText(/Verilator is not installed/);
  expect(finding.classList.contains("workflow-finding-blocked")).toBe(true);
  expect(document.querySelector("li.workflow-finding-error")).toBeTruthy();
  expect(document.querySelector("li.workflow-finding-warning")).toBeTruthy();
  // 环境未就绪的节点用 blocked 描边，而不是与结构错误共用一种红色。
  expect(document.querySelectorAll("g.workflow-node-blocked")).toHaveLength(1);
  expect(document.querySelectorAll("g.workflow-node-error")).toHaveLength(1);
  await waitFor(() => expect(consoleLines().some((line) => line.includes("1 structural error(s), 1 warning(s), 1 node(s) not runnable here"))).toBe(true));
});

it("plays back a published version read-only without touching the draft", async () => {
  const { find, requests } = mount();
  await canvasReady();
  fireEvent.click(screen.getByRole("button", { name: "v2" }));
  await waitFor(() => expect(document.querySelectorAll("g.workflow-node")).toHaveLength(3));
  const canvas = screen.getByLabelText("Verification workflow canvas");
  expect(within(canvas).getByRole("button", { name: "simulation_1 (simulation)" })).toBeTruthy();
  expect(screen.getByText(/Showing published version v2 read-only/)).toBeTruthy();
  // 只读回放期间一个写请求都不许发出去。
  expect(requests().some((entry) => (entry.init.method ?? "GET") !== "GET")).toBe(false);
  fireEvent.click(screen.getByRole("button", { name: "back to the draft" }));
  await waitFor(() => expect(document.querySelectorAll("g.workflow-node")).toHaveLength(2));
  expect(find("PUT", draftUrl)).toBeUndefined();
});

it("refuses an edge the local rules already know is wrong and says so in the console", async () => {
  const { requests } = mount();
  await canvasReady();
  fireEvent.click(screen.getByRole("button", { name: "Add Simulation" }));
  await waitFor(() => expect(document.querySelectorAll("g.workflow-node")).toHaveLength(3));
  // lint 的 report 是 lint_report，喂不进 simulation 的 rtl(rtl_bundle)。
  const outPorts = Array.from(document.querySelectorAll("circle.workflow-port-out"));
  const inPorts = Array.from(document.querySelectorAll("circle.workflow-port-in"));
  fireEvent.mouseDown(outPorts[1]!);
  fireEvent.mouseDown(inPorts[1]!);
  await waitFor(() => expect(consoleLines().some((line) => line.includes("Artifact type mismatch"))).toBe(true));
  expect(document.querySelectorAll("path.workflow-link-data")).toHaveLength(1);
  expect(requests().every((entry) => (entry.init.method ?? "GET") === "GET")).toBe(true);
});

it("keeps unsaved edits across a reload of an unchanged server head", async () => {
  mount();
  await canvasReady();
  fireEvent.click(screen.getByRole("button", { name: "Add Simulation" }));
  expect(document.querySelectorAll("g.workflow-node")).toHaveLength(3);
  fireEvent.click(screen.getByRole("button", { name: "Reload draft" }));
  // 服务端 head 没变（同一 version+checksum），本地编辑不能被回滚掉。
  await waitFor(() => expect(consoleLines().some((line) => line.includes("the unsaved local edits were kept"))).toBe(true));
  expect(document.querySelectorAll("g.workflow-node")).toHaveLength(3);
  expect(screen.getByText(/Unsaved local edits/)).toBeTruthy();
});

it("warns instead of silently replacing edits when the server head moved", async () => {
  let reads = 0;
  const moved = draftBody(6, { ...draftGraph, nodes: [...draftGraph.nodes, simulationNode] });
  mount({ overrides: (url, init) => {
    if (url === draftUrl && (init.method ?? "GET") === "PUT") return null;
    if (url === draftUrl && (init.method ?? "GET") === "GET") {
      reads += 1;
      return json(reads === 1 ? draftBody(4) : moved, 200, { ETag: reads === 1 ? '"draft-4"' : '"draft-6"' });
    }
    return null;
  } });
  await canvasReady();
  fireEvent.click(screen.getByRole("button", { name: "Add Lint" }));
  expect(document.querySelectorAll("g.workflow-node")).toHaveLength(3);
  fireEvent.click(screen.getByRole("button", { name: "Reload draft" }));
  await waitFor(() => expect(consoleLines().some((line) => line.includes("unsaved local edits were replaced"))).toBe(true));
  // 覆盖后 canvas 与服务端一致，脏标记必须消失。
  expect(screen.getByText(/Canvas matches the saved draft/)).toBeTruthy();
});

it("overlays stage state from one real run and counts the stages with no node", async () => {
  mount();
  await canvasReady();
  fireEvent.change(screen.getByLabelText("Run"), { target: { value: runId } });
  await waitFor(() => expect(document.querySelector("text.workflow-node-runtime")).toBeTruthy());
  expect(document.querySelectorAll("text.workflow-node-runtime")).toHaveLength(1);
  expect(screen.getByText(/1 stage\(s\) in that run have no node on this canvas/)).toBeTruthy();
});

it("gives a viewer the canvas but no way to write", async () => {
  const { requests } = mount({ canManage: false });
  await canvasReady();
  expect(screen.getByRole("button", { name: "Add Lint" }).hasAttribute("disabled")).toBe(true);
  expect(screen.getByRole("button", { name: "Save draft" }).hasAttribute("disabled")).toBe(true);
  expect(screen.getByRole("button", { name: "Publish version" }).hasAttribute("disabled")).toBe(true);
  expect(screen.getByText("Your role can read the binding but cannot change it.")).toBeTruthy();
  expect(requests().every((entry) => (entry.init.method ?? "GET") === "GET")).toBe(true);
});

it("reports a missing workflow tool instead of an empty library", async () => {
  mount({ overrides: (url) => (url === capabilitiesUrl
    ? json({ code: "NOT_INSTALLED", message: "workflow catalogue unavailable" }, 404)
    : null) });
  const notice = await screen.findByText("Workflow node catalogue is unavailable");
  expect(notice.closest("[role=alert]")?.textContent).toContain("No legacy fallback was used");
  expect(notice.closest("[role=alert]")?.textContent).toContain("not installed in this deployment");
});

it("replaces an empty canvas with the lint to simulation skeleton but never a drawn one", async () => {
  const { find } = mount({ overrides: (url, init) => {
    if (url === draftUrl && (init.method ?? "GET") === "GET") {
      return json(draftBody(1, null), 200, { ETag: '"draft-1"' });
    }
    return null;
  } });
  await waitFor(() => expect(screen.getByText(/No saved draft for this task yet/)).toBeTruthy());
  const insert = screen.getByRole("button", { name: /Insert lint/ });
  expect(insert.hasAttribute("disabled")).toBe(false);
  fireEvent.click(insert);
  expect(document.querySelectorAll("g.workflow-node")).toHaveLength(2);
  expect(screen.getByText(/Inserted the lint/)).toBeTruthy();
  expect(find("PUT", draftUrl)).toBeUndefined();
  // 已画好的图只能被追加，不能被骨架整图替换。
  fireEvent.click(screen.getByRole("button", { name: "Insert lint → simulation" }));
  await waitFor(() => expect(consoleLines().some((line) => line.includes("Appended 2 node(s)"))).toBe(true));
  expect(document.querySelectorAll("g.workflow-node")).toHaveLength(4);
});

it("replaces the whole binding set with the pointers the form shows", async () => {
  const { find } = mount();
  await canvasReady();
  const form = screen.getByRole("button", { name: "Save binding" }).closest("form");
  expect(form).toBeTruthy();
  fireEvent.submit(form as HTMLFormElement);
  await waitFor(() => expect(find("PUT", bindingUrl)).toBeTruthy());
  const written = find("PUT", bindingUrl)!;
  expect(written.headers.get("If-Match")).toBe('"bind-1"');
  expect(JSON.parse(String(written.init.body))).toEqual({
    schema: 1, revision_id: head, plan_version_id: null, workflow_version_id: versionId, simulator_profile_id: null,
  });
  await waitFor(() => expect(consoleLines().some((line) => line.includes("Task binding updated"))).toBe(true));
});
