import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { docFromLegacy } from "../lib/blockdiagram/doc";
import { DRAFT_KEY_PREFIX, encodeDraft } from "../lib/blockdiagram/drafts";
import { fifoStarterDesign } from "../lib/rtlDesign";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, expect, it, vi } from "vitest";
import { evidenceResponse, installEvidenceBrowserApis, reportFixture } from "../test/reportFixtures";

beforeEach(installEvidenceBrowserApis);

import { createEnterpriseClient } from "../api/enterprise";
import type { DesignDraft, VerificationPlanVersion, VerificationTaskView } from "../api/workspace";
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
const scope = { tenant: "tenant", project: "project", workspace: "main" };
const resources = { cpus: 1, memory_mib: 1024, timeout_s: 60 };
const workflow = { workflow_id: "managed-eda", version: 1,
  stages: [{ stage_id: "lint", kind: "lint" }, { stage_id: "simulation", kind: "simulation" }],
  edges: [{ upstream_id: "lint", output_name: "lint", downstream_id: "simulation", input_name: "lint", required: true }] };
const runView = { run_id: run, design_id: design, design_revision_id: old, scope, state: "QUEUED", workflow_id: workflow.workflow_id,
  workflow_version: workflow.version, workflow_sha256: `sha256:${"c".repeat(64)}`, snapshot_hash: `sha256:${"a".repeat(64)}`,
  binding_checksum: `sha256:${"b".repeat(64)}`, generation: 1, created_at: "2026-12-01T10:00:00Z", finished_at: null,
  spec: { runtime_profile: "managed-eda", runtime_profile_version: 1, approved_resources: resources, requested_resources: resources }, manifest: null };
const revision = (id: string, seq: number) => ({ design_revision_id: id, seq, top_module: "fifo",
  verification_package: "fifo", snapshot_hash: `sha256:${id.repeat(2)}`, restored_from: null, message: "" });
const designView = { design_id: design, display_name: "FIFO", design_key: "fifo", top_module: "fifo",
  head_revision_id: head, head_seq: 2, draft_version: 0, head: revision(head, 2) };

function json(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

function mount(suffix: string, handler: (url: string, request: RequestInit) => Response, allowed = true,
  role: "developer" | "viewer" = "developer") {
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
    return handler(url, init);
  });
  const client = createEnterpriseClient({ fetchImpl });
  render(<I18nProvider initialLang="en"><MemoryRouter initialEntries={[`${route}${suffix}`]}><Routes>
    <Route path="/workspaces/:tenant/:project/:workspace/*" element={<WorkspaceFlow client={client} />} />
  </Routes></MemoryRouter></I18nProvider>);
  return fetchImpl;
}

function draft(text: string): DesignDraft {
  return { schema: 3, design_id: design, base_revision_id: head, top_module: "fifo", entry_file: "fifo.sv",
    files: [{ path: "fifo.sv", text, role: "source" }], include_dirs: ["."], parameters: {},
    design_configuration: { verification_package: "fifo" } };
}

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

it("defaults a new server draft to the registered legacy verification package", async () => {
  const saved: DesignDraft[] = [];
  mount(`/designs/${design}/canvas`, (url, request) => {
    if (url === path) return json(designView);
    if (url === emptyTasks) return json({ items: [], total: 0 });
    if (url === `${path}/revisions`) return json({ items: [], next_before_seq: null });
    if (url === `${path}/draft` && request.method === "PUT") {
      saved.push(JSON.parse(String(request.body)));
      return json({ version: 1, draft: saved[0] });
    }
    if (url === `${path}/draft`) return json({ version: 0, draft: null });
    throw new Error(`Unexpected request: ${request.method} ${url}`);
  });
  const field = await screen.findByLabelText("Verification package") as HTMLInputElement;
  expect(field.value).toBe("legacy");
  fireEvent.change(screen.getByLabelText("RTL source"), { target: { value: "module fifo; endmodule" } });
  fireEvent.click(screen.getByRole("button", { name: "Save server draft" }));
  await screen.findByText("Saved server draft v1");
  expect(saved[0]?.design_configuration.verification_package).toBe("legacy");
});

it("keeps conflicting edits local, saves with the adopted CAS version, and restores with explicit confirmation", async () => {
  const server = draft("module fifo; /* server */ endmodule");
  const local = "module fifo; /* local */ endmodule";
  let version = 1;
  let body = draft("module fifo; endmodule");
  let conflicted = false;
  const writes: string[] = [];
  mount(`/designs/${design}/canvas`, (url, request) => {
    if ((request.method ?? "GET") === "GET") {
      if (url === path) return json(designView);
      if (url === emptyTasks) return json({ items: [], total: 0 });
      if (url === `${path}/draft`) return json({ version, draft: body });
      if (url === `${path}/revisions`) return json({ items: [revision(head, 2), revision(old, 1)], next_before_seq: null });
    }
    expect(new Headers(request.headers).get("X-CSRF-Token")).toBe(csrf);
    if (url === `${path}/draft` && request.method === "PUT") {
      writes.push(`save:${new Headers(request.headers).get("If-Match")}`);
      if (!conflicted) {
        conflicted = true; version = 2; body = server;
        return json({ code: "CONFLICT", message: "version changed" }, 409);
      }
      body = JSON.parse(String(request.body)); version = 3;
      expect(body.files[0]?.text).toBe(local);
      return json({ version, draft: body });
    }
    if (url === `${path}/revisions` && request.method === "POST") {
      expect(JSON.parse(String(request.body)).expected_draft_version).toBe(3);
      writes.push("commit:3"); version = 4;
      return json({ design_revision_id: head, created: true }, 201);
    }
    if (url === `${path}/revisions/${old}/restore-commit`) {
      expect(new Headers(request.headers).get("Idempotency-Key")).toBeTruthy();
      expect(JSON.parse(String(request.body))).toMatchObject({ expected_draft_version: 4, confirmation: true });
      writes.push("restore:4"); version = 5; body = server;
      return json({ design_revision_id: "e".repeat(32), created: true }, 201);
    }
    throw new Error(`Unexpected request: ${request.method} ${url}`);
  });
  const source = await screen.findByLabelText("RTL source") as HTMLTextAreaElement;
  fireEvent.change(source, { target: { value: local } });
  fireEvent.click(screen.getByRole("button", { name: "Save server draft" }));
  await screen.findByRole("heading", { name: "Draft conflict" });
  expect(source.value).toBe(local);
  expect(writes).toEqual(["save:1"]);
  fireEvent.click(screen.getByRole("button", { name: "Keep local as next draft" }));
  fireEvent.click(screen.getByRole("button", { name: "Save server draft" }));
  await screen.findByText("Saved server draft v3");
  fireEvent.click(screen.getByRole("button", { name: "Commit revision" }));
  await screen.findByText(`Committed revision ${head}`);
  fireEvent.click(screen.getByRole("tab", { name: "Revisions" }));
  fireEvent.change(screen.getByLabelText("Restore revision ID"), { target: { value: old } });
  expect((screen.getByRole("button", { name: "Restore and commit" }) as HTMLButtonElement).disabled).toBe(true);
  fireEvent.click(screen.getByLabelText("Replace the server draft and create a new revision"));
  fireEvent.click(screen.getByRole("button", { name: "Restore and commit" }));
  await screen.findByText(`Committed revision ${"e".repeat(32)}`);
  expect(source.value).toBe("module fifo; /* server */ endmodule");
  expect(writes).toEqual(["save:1", "save:2", "commit:3", "restore:4"]);
});

it("uses the server diagram and keeps completed canvas edits in the same CAS draft as RTL", async () => {
  const empty = docFromLegacy({ schema: 1, design: "fifo", modules: [], nets: [] });
  const server = { ...draft("module fifo; endmodule"), diagram: { ...empty } };
  let version = 3;
  const writes: DesignDraft[] = [];
  mount(`/designs/${design}/canvas`, (url, request) => {
    if (url === path) return json(designView);
    if (url === emptyTasks) return json({ items: [], total: 0 });
    if (url === `${path}/revisions`) return json({ items: [], next_before_seq: null });
    if (url === `${path}/draft` && request.method === "PUT") {
      expect(new Headers(request.headers).get("If-Match")).toBe("3");
      writes.push(JSON.parse(String(request.body)));
      version = 4;
      return json({ code: "CONFLICT", message: "server changed" }, 409);
    }
    if (url === `${path}/draft`) return json({ version, draft: server });
    throw new Error(`Unexpected request: ${request.method} ${url}`);
  });
  fireEvent.click(await screen.findByRole("button", { name: "Diagram" }));
  const canvas = await screen.findByLabelText("Block diagram canvas");
  await screen.findByText("0 blocks · 0 connections in this view");
  fireEvent.click(screen.getByRole("button", { name: "Place block" }));
  fireEvent.pointerDown(canvas, { clientX: 300, clientY: 220 });
  expect(screen.getByText("1 blocks · 0 connections in this view")).toBeTruthy();
  fireEvent.keyDown(window, { key: "Delete" });
  expect(screen.getByText("1 blocks · 0 connections in this view")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Undo diagram edit" }));
  expect(screen.getByText("0 blocks · 0 connections in this view")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Redo diagram edit" }));
  expect(writes).toEqual([]);
  fireEvent.click(screen.getByRole("button", { name: "Save server draft" }));
  await screen.findByRole("heading", { name: "Draft conflict" });
  expect(writes).toHaveLength(1);
  expect(writes[0]).toMatchObject({ files: server.files, diagram: {
    schema: 2, design: "fifo", block_order: ["m1"], blocks: { m1: { kind: "register" } },
  } });
  expect(screen.getByText("1 blocks · 0 connections in this view")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Discard local edits and load server draft" }));
  expect(screen.getByText("Server draft v4 · Saved")).toBeTruthy();
  expect(screen.getByText("0 blocks · 0 connections in this view")).toBeTruthy();
  expect((screen.getByRole("button", { name: "Undo diagram edit" }) as HTMLButtonElement).disabled).toBe(true);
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
  expect(screen.getByText(/Testcase rows are parsed only from checksum-verified results.xml/)).toBeTruthy();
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
  expect(screen.getAllByRole("button", { name: "Pause events" })).toHaveLength(1);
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

it("renders checksum-verified results XML without inventing structured testcases", async () => {
  const xml = '<testsuites><testsuite name="fifo_test" tests="7" failures="0" skipped="0"><testcase name="reset" /></testsuite></testsuites>';
  const fixture = reportFixture({ xml, counts: { tests: 7, failures: 0, skipped: 0 } });
  mount(`/reports/${run}?manifest=4`, (url) => {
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

it("lists only published reports, deduplicates recent results, and links the current manifest", async () => {
  const unpublishedId = "7".repeat(32);
  const recentOnlyId = "8".repeat(32);
  const checksum = `sha256:${"d".repeat(64)}`;
  const published = { ...runView, state: "FAILED", finished_at: "2026-12-01T10:01:00Z",
    manifest: { filename: "manifest-4.json", checksum, version: 4 } };
  const recentOnly = { ...published, run_id: recentOnlyId, design_id: "9".repeat(32),
    manifest: { filename: "manifest-2.json", checksum, version: 2 } };
  mount("/reports", (url) => {
    if (url === `${api}/runs?limit=100`) return json([published, { ...runView, run_id: unpublishedId, state: "PASSED" }]);
    if (url === `${api}/overview`) return json({ recent_results: [{ ...published, manifest: { ...published.manifest, version: 3 } }, recentOnly] });
    if (url === `${api}/designs?limit=100`) return json({ items: [designView] });
    throw new Error(`Unexpected request: ${url}`);
  });
  await screen.findByRole("heading", { name: "Reports" });
  expect(screen.getByText("Showing 2 published reports from 2 loaded runs. At most 100 recent runs are loaded; this is not a complete historical index.")).toBeTruthy();
  expect(screen.getAllByRole("row")).toHaveLength(3);
  expect(screen.queryByText(unpublishedId)).toBeNull();
  expect(screen.getByRole("link", { name: "Manifest v4" }).getAttribute("href")).toBe(`${route}/reports/${run}?manifest=4`);
  expect(screen.queryByRole("link", { name: "Manifest v3" })).toBeNull();
  expect(screen.getByRole("link", { name: "Manifest v2" }).getAttribute("href")).toBe(`${route}/reports/${recentOnlyId}?manifest=2`);
  expect(screen.getByText("9".repeat(32))).toBeTruthy();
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
    if (url.startsWith(api)) return json({ code: "UNAVAILABLE", message: "not enabled" }, 503);
    throw new Error(`Unexpected request: ${url}`);
  });
  await screen.findByRole("heading", { name: "Published reports could not be loaded" });
  expect(screen.getByText(/No legacy fallback was used/)).toBeTruthy();
  // 503 不带工具错误码时只能说是服务故障，不得规约成“这个能力未部署”。
  expect(screen.queryByText("Published reports is not enabled")).toBeNull();
});

it("creates tasks, appends idempotent plans, and keeps local edits on an ETag conflict", async () => {
  let current: VerificationTaskView | null = null;
  const plans: VerificationPlanVersion[] = [];
  const planWrites: unknown[] = [];
  let patches = 0;
  mount(`/designs/${design}/canvas`, (url, request) => {
    const method = request.method ?? "GET";
    if (url === path) return json(designView);
    if (url === emptyTasks) return json({ items: current ? [current] : [], total: current ? 1 : 0 });
    if (url === `${path}/draft`) return json({ version: 0, draft: null });
    if (url === `${path}/revisions`) return json({ items: [], next_before_seq: null });
    if (url === profilesPath) return json(profiles);
    if (url === plansPath && method === "GET") return json({ items: plans, total: plans.length });
    if (url === taskRunsPath) return json([]);
    if (url === `${path}/tasks` && method === "POST") {
      expect(new Headers(request.headers).get("X-CSRF-Token")).toBe(csrf);
      expect(new Headers(request.headers).get("Idempotency-Key")).toBeTruthy();
      expect(JSON.parse(String(request.body))).toEqual({ task_key: "fifo-regression", name: "FIFO regression", description: "Regression context" });
      current = task();
      return json({ task: current, initial_plan: null }, 201);
    }
    if (url === `${path}/tasks/${taskId}` && method === "GET") {
      if (!current) throw new Error("missing task");
      return json(current);
    }
    if (url === `${path}/tasks/${taskId}` && method === "PATCH") {
      patches += 1;
      expect(new Headers(request.headers).get("X-CSRF-Token")).toBe(csrf);
      expect(new Headers(request.headers).get("If-Match")).toBe(`"${current?.version}"`);
      if (patches === 1) {
        current = { ...current!, version: 2 };
        return json({ code: "CONFLICT", message: "task changed" }, 409);
      }
      current = { ...current!, ...JSON.parse(String(request.body)), version: 3 };
      return json(current);
    }
    if (url === plansPath && method === "POST") {
      expect(new Headers(request.headers).get("X-CSRF-Token")).toBe(csrf);
      expect(new Headers(request.headers).get("Idempotency-Key")).toBeTruthy();
      const body = JSON.parse(String(request.body));
      planWrites.push(body);
      const existing = plans.find((item) => item.profile === body.profile && item.profile_version === body.profile_version
        && JSON.stringify(item.resources) === JSON.stringify(body.resources) && item.top_module === body.top_module
        && item.accept_clamp === body.accept_clamp);
      if (existing) return json({ plan: existing, created: false });
      const created = { ...plan(plans.length + 1), resources: body.resources, top_module: body.top_module,
        accept_clamp: body.accept_clamp, message: body.message };
      plans.push(created);
      current = { ...current!, latest_plan_version_id: created.plan_version_id, latest_plan_version: created.version };
      return json({ plan: created, created: true }, 201);
    }
    throw new Error(`Unexpected request: ${method} ${url}`);
  });
  fireEvent.click(await screen.findByRole("tab", { name: "Verification" }));
  fireEvent.click(await screen.findByText("Create verification task"));
  fireEvent.change(screen.getByLabelText("Task key"), { target: { value: "fifo-regression" } });
  fireEvent.change(screen.getByLabelText("Task name"), { target: { value: "FIFO regression" } });
  fireEvent.change(screen.getByLabelText("Description"), { target: { value: "Regression context" } });
  fireEvent.click(screen.getByRole("button", { name: "Create task" }));
  await waitFor(() => expect((screen.getByLabelText("Verification task") as HTMLSelectElement).value).toBe(taskId));
  const cpus = await screen.findByLabelText("CPUs");
  fireEvent.change(cpus, { target: { value: "2" } });
  fireEvent.change(screen.getByLabelText("Top module override"), { target: { value: "" } });
  fireEvent.change(screen.getByLabelText("Plan message"), { target: { value: "baseline" } });
  fireEvent.click(screen.getByRole("button", { name: "Create plan version" }));
  await screen.findByText("Created Plan v1.");
  fireEvent.change(screen.getByLabelText("Plan message"), { target: { value: "same normalized content" } });
  fireEvent.click(screen.getByRole("button", { name: "Create plan version" }));
  await screen.findByText("Reused identical Plan v1.");
  fireEvent.change(screen.getByLabelText("CPUs"), { target: { value: "3" } });
  fireEvent.click(screen.getByRole("button", { name: "Create plan version" }));
  await screen.findByText("Created Plan v2.");
  expect(planWrites).toHaveLength(3);
  expect(planWrites[0]).toMatchObject({ profile: "managed-simulation", profile_version: 2, top_module: null,
    resources: { cpus: 2, memory_mib: 1024, timeout_s: 60 }, accept_clamp: false, message: "baseline" });
  expect(planWrites[1]).toMatchObject({ message: "same normalized content", resources: { cpus: 2 } });
  expect(planWrites[2]).toMatchObject({ resources: { cpus: 3 } });
  const name = screen.getByDisplayValue("FIFO regression") as HTMLInputElement;
  fireEvent.change(name, { target: { value: "Local rename" } });
  fireEvent.click(screen.getByRole("button", { name: "Archive task" }));
  await screen.findByText("Task ETag conflict");
  expect(name.value).toBe("Local rename");
  expect(patches).toBe(1);
  fireEvent.click(screen.getByRole("button", { name: "Reload task" }));
  await waitFor(() => expect(name.value).toBe("FIFO regression"));
  fireEvent.click(screen.getByRole("button", { name: "Archive task" }));
  await screen.findByText("Archived tasks keep their plans readable but cannot append new versions.");
  expect((screen.getByLabelText("Task status") as HTMLSelectElement).value).toBe("archived");
  expect(screen.queryByRole("button", { name: "Create plan version" })).toBeNull();
  expect(screen.queryByRole("link", { name: /New run from this task/ })).toBeNull();
  expect(screen.getByRole("button", { name: "Plan v2 · current" })).toBeTruthy();
});

it("keeps task plans readable for viewers and blocks run creation without issuing writes", async () => {
  const visibleTask = { ...task(), latest_plan_version_id: planId, latest_plan_version: 1 };
  const boundRun = { ...runView, verification_task_id: taskId, verification_plan_version_id: planId,
    verification_plan_version: 1, verification_plan_checksum: plan().checksum };
  const fetchImpl = mount(`/designs/${design}/canvas?task=${taskId}&plan=${planId}`, (url) => {
    if (url === path) return json(designView);
    if (url === emptyTasks) return json({ items: [visibleTask], total: 1 });
    if (url === `${path}/draft`) return json({ version: 0, draft: null });
    if (url === `${path}/revisions`) return json({ items: [revision(head, 2)], next_before_seq: null });
    if (url === plansPath) return json({ items: [plan()], total: 1 });
    if (url === taskRunsPath) return json([boundRun]);
    if (url === profilesPath) return json(profiles);
    throw new Error(`Unexpected request: ${url}`);
  }, true, "viewer");
  fireEvent.click(await screen.findByRole("tab", { name: "Verification" }));
  await screen.findByText("Regression context");
  expect(screen.getByText("Plan v1 · current")).toBeTruthy();
  expect(screen.queryByText("Create verification task")).toBeNull();
  expect(screen.queryByRole("button", { name: "Save task changes" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Create plan version" })).toBeNull();
  expect(screen.queryByRole("link", { name: /New run from this task/ })).toBeNull();
  expect((screen.getByRole("button", { name: "Save server draft" }) as HTMLButtonElement).disabled).toBe(true);
  fireEvent.click(screen.getByRole("link", { name: "Verify" }));
  await screen.findByText("Your role can view execution evidence but cannot create runs.");
  expect(fetchImpl.mock.calls.some(([, init]) => ["POST", "PUT", "PATCH", "DELETE"].includes(init?.method ?? "GET"))).toBe(false);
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
  expect(screen.getByText(/Current Plan v1/)).toBeTruthy();
});

it("imports a local diagram explicitly without changing RTL or other draft inputs on CAS conflict", async () => {
  const imported = docFromLegacy(fifoStarterDesign());
  const count = Object.keys(imported.blocks).length;
  const connections = Object.keys(imported.nets).length;
  const payload = encodeDraft(imported, 123);
  localStorage.setItem(`${DRAFT_KEY_PREFIX}fifo`, payload);
  const server: DesignDraft = { ...draft("module fifo; /* server */ endmodule"), parameters: { DEPTH: 16 },
    declared_ports: [{ name: "clk", direction: "input", width: 1 }], constraints: [{ name: "clock", kind: "clock" }],
    diagram: { ...docFromLegacy({ schema: 1, design: "fifo", modules: [], nets: [] }) } };
  let version = 3;
  const writes: DesignDraft[] = [];
  mount(`/designs/${design}/canvas`, (url, request) => {
    if (url === path) return json(designView);
    if (url === emptyTasks) return json({ items: [], total: 0 });
    if (url === `${path}/revisions`) return json({ items: [], next_before_seq: null });
    if (url === `${path}/draft` && request.method === "PUT") {
      expect(new Headers(request.headers).get("If-Match")).toBe("3");
      writes.push(JSON.parse(String(request.body)));
      version = 4;
      return json({ code: "CONFLICT", message: "server changed" }, 409);
    }
    if (url === `${path}/draft`) return json({ version, draft: server });
    throw new Error(`Unexpected request: ${request.method} ${url}`);
  });
  fireEvent.click(await screen.findByRole("button", { name: "Diagram" }));
  await screen.findByLabelText("Block diagram canvas");
  fireEvent.click(screen.getByText("Import local draft"));
  fireEvent.change(await screen.findByLabelText("Local draft"), { target: { value: "localstorage:fifo" } });
  fireEvent.click(screen.getByRole("button", { name: "Apply selected diagram" }));
  await screen.findByText("Diagram imported into the local draft. Save the server draft to persist it.");
  expect(screen.getByText(`${count} blocks · ${connections} connections in this view`)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Save server draft" }));
  await screen.findByRole("heading", { name: "Draft conflict" });
  expect(writes).toHaveLength(1);
  expect(writes[0]).toMatchObject({ files: server.files, parameters: server.parameters,
    declared_ports: server.declared_ports, constraints: server.constraints, top_module: server.top_module,
    design_configuration: server.design_configuration, diagram: imported });
  expect((screen.getByLabelText("RTL source") as HTMLTextAreaElement).value).toBe(server.files[0]?.text);
  expect(screen.getByText(`${count} blocks · ${connections} connections in this view`)).toBeTruthy();
  expect(localStorage.getItem(`${DRAFT_KEY_PREFIX}fifo`)).toBe(payload);
});

it("imports diagram JSON as a diagram only and saves it with the unchanged server draft inputs", async () => {
  const imported = docFromLegacy(fifoStarterDesign());
  const server = draft("module fifo; endmodule");
  const writes: DesignDraft[] = [];
  mount(`/designs/${design}/canvas`, (url, request) => {
    if (url === path) return json(designView);
    if (url === emptyTasks) return json({ items: [], total: 0 });
    if (url === `${path}/revisions`) return json({ items: [], next_before_seq: null });
    if (url === `${path}/draft` && request.method === "PUT") {
      writes.push(JSON.parse(String(request.body)));
      return json({ version: 1, draft: writes[0] });
    }
    if (url === `${path}/draft`) return json({ version: 0, draft: server });
    throw new Error(`Unexpected request: ${request.method} ${url}`);
  });
  fireEvent.click(await screen.findByRole("button", { name: "Diagram" }));
  const file = new File([JSON.stringify(imported)], "fifo-diagram.json", { type: "application/json" });
  Object.defineProperty(file, "text", { value: async () => JSON.stringify(imported) });
  fireEvent.change(await screen.findByLabelText("Replace diagram from JSON"), { target: { files: [file] } });
  await screen.findByText("Diagram imported into the local draft. Save the server draft to persist it.");
  fireEvent.click(screen.getByRole("button", { name: "Save server draft" }));
  await screen.findByText("Saved server draft v1");
  expect(writes[0]).toMatchObject({ files: server.files, parameters: server.parameters, diagram: imported });
});

it("loads design runs only from the Runs tab and filters them to the current design", async () => {
  let runReads = 0;
  const otherDesignRun = { ...runView, run_id: "0".repeat(32), design_id: "1".repeat(32) };
  mount(`/designs/${design}/canvas`, (url) => {
    if (url === path) return json(designView);
    if (url === `${path}/draft`) return json({ version: 0, draft: draft("module fifo; endmodule") });
    if (url === `${path}/revisions`) return json({ items: [revision(head, 2)], next_before_seq: null });
    if (url === `${api}/runs?limit=100`) { runReads += 1; return json([runView, otherDesignRun]); }
    throw new Error(`Unexpected request: ${url}`);
  });
  await screen.findByLabelText("RTL source");
  expect(runReads).toBe(0);
  fireEvent.click(screen.getByRole("tab", { name: "Runs" }));
  expect(await screen.findByRole("link", { name: run })).toBeTruthy();
  expect(screen.queryByRole("link", { name: otherDesignRun.run_id })).toBeNull();
  expect(screen.getByText(old)).toBeTruthy();
  expect(runReads).toBe(1);
  fireEvent.click(screen.getByRole("tab", { name: "Design" }));
  fireEvent.click(screen.getByRole("tab", { name: "Runs" }));
  expect(runReads).toBe(1);
});

it("loads all runs with real design names and states without fake pagination", async () => {
  mount("/runs", (url) => {
    if (url === `${api}/runs?limit=100`) return json([runView]);
    if (url === `${api}/designs?limit=100`) return json({ items: [{ ...designView, top_module: "fifo" }], total: 1 });
    throw new Error(`Unexpected request: ${url}`);
  });
  expect(await screen.findByRole("heading", { name: "All Runs" })).toBeTruthy();
  expect(await screen.findByRole("link", { name: /FIFO/ })).toBeTruthy();
  expect(screen.getByRole("table").textContent).toContain("QUEUED");
  expect(screen.getByText(/at most 100 runs loaded/)).toBeTruthy();
  expect(screen.queryByRole("button", { name: /next page/i })).toBeNull();
});

it("shows a service failure instead of an empty success page when runs return 503", async () => {
  mount("/runs", () => json({ code: "EXECUTION_UNAVAILABLE", message: "not enabled" }, 503));
  expect(await screen.findByRole("heading", { name: "Unified runs could not be loaded" })).toBeTruthy();
  expect(screen.getByText(/No legacy fallback was used/)).toBeTruthy();
  expect(screen.queryByText("No runs.")).toBeNull();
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
  expect(screen.getByRole("heading", { name: "Verify FIFO" })).toBeTruthy();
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
