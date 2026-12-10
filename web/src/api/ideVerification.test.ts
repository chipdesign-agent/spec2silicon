import { expect, it } from "vitest";

import type { IdeTransport } from "./ideDesigns";
import { bindIdeVerification,
  type IdePlanInputPin, type IdeProfileSpec, type IdeWorkflowGraph } from "./ideVerification";

const scope = { tenant: "tenant", project: "project", workspace: "main" };
const root = "/api/v3/workspaces/tenant/project/main";
const taskId = "t".repeat(32);
const designId = "d".repeat(32);
const planVersionId = "p".repeat(32);
const profileId = "a".repeat(32);
const versionId = "v".repeat(32);

const graph: IdeWorkflowGraph = { schema: 1, nodes: [], data_edges: [], control_edges: [] };

/** profile 正文里没有 argv / 镜像 / 宿主路径入口，因此最小合法体只能长这样。 */
const spec: IdeProfileSpec = {
  schema: 1,
  catalogue_profile_id: "c".repeat(32),
  hdl_standard: "systemverilog-2017",
  trace_format: "vcd",
  coverage: false,
  stages: ["simulation"],
  resources: { cpus: 2, memory_mib: 2048, timeout_s: 300 },
  provider_id: null,
  notes: "",
};

const pin: IdePlanInputPin = {
  schema: 2,
  revision_id: "f".repeat(32),
  workflow_version_id: null,
  simulator_profile_version_id: null,
  top_module: "fifo",
  resources: { cpus: 2, memory_mib: 2048, timeout_s: 300 },
  accept_clamp: true,
  seed: null,
  repeats: 1,
  providers: [{ stage: "simulation", backend: "local", provider_id: null, recipe: "verilator-cocotb", max_attempts: 2 }],
  assets: { files: [{ path: "tb/test_fifo.py", role: "testbench", checksum: `sha256:${"a".repeat(64)}`, size_bytes: 120 }],
    expected_tests: 3, entry_file: null, notes: "" },
  agent: { enabled: false, max_generations: 0, max_iterations: 0, llm_calls_budget: 0, model_ref: null },
  notes: "",
};

interface Call {
  path: string;
  init: RequestInit;
  mutating: boolean;
}

function recording(handler: (path: string, init: RequestInit) => Response = () => json({})) {
  const calls: Call[] = [];
  const transport: IdeTransport = async (path, init = {}, mutating = false) => {
    calls.push({ path, init, mutating });
    return handler(path, init);
  };
  return { client: bindIdeVerification(transport, scope), calls };
}

function json(body: unknown, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { "Content-Type": "application/json", ...headers },
  });
}

function headersOf(call: Call): Headers {
  return new Headers(call.init.headers);
}

function bodyOf(call: Call): Record<string, unknown> {
  return JSON.parse(String(call.init.body)) as Record<string, unknown>;
}

it("reads the draft as a non-mutating GET and forwards both the ETag and the abort signal", async () => {
  const controller = new AbortController();
  const { client, calls } = recording(() => json({ schema: 1, task_id: taskId }, { ETag: '"draft-7"' }));
  const resource = await client.workflowDraft(taskId, controller.signal);
  expect(calls[0]!.path).toBe(`${root}/tasks/${taskId}/workflow/draft`);
  expect(calls[0]!.mutating).toBe(false);
  expect(calls[0]!.init.signal).toBe(controller.signal);
  expect(resource.etag).toBe('"draft-7"');
});

it("writes the whole draft back with the draft ETag bound to If-Match", async () => {
  const { client, calls } = recording();
  await client.saveWorkflowDraft(taskId, graph, "add coverage node", '"draft-7"');
  const call = calls[0]!;
  expect(call.path).toBe(`${root}/tasks/${taskId}/workflow/draft`);
  expect(call.init.method).toBe("PUT");
  expect(call.mutating).toBe(true);
  expect(headersOf(call).get("If-Match")).toBe('"draft-7"');
  expect(headersOf(call).get("Content-Type")).toBe("application/json");
  expect(bodyOf(call)).toEqual({ schema: 1, graph, message: "add coverage node" });
});

it("sends an explicit null graph when validation should read the saved head", async () => {
  const { client, calls } = recording();
  await client.validateWorkflow(taskId);
  expect(calls[0]!.path).toBe(`${root}/tasks/${taskId}/workflow/validate`);
  expect(calls[0]!.init.method).toBe("POST");
  expect(bodyOf(calls[0]!)).toEqual({ schema: 1, graph: null });
});

it("validates an unsaved canvas when the caller supplies the graph", async () => {
  const { client, calls } = recording();
  await client.validateWorkflow(taskId, graph);
  expect(bodyOf(calls[0]!).graph).toEqual(graph);
});

it("publishes without a graph body and keeps If-Match on the draft head", async () => {
  const { client, calls } = recording();
  await client.publishWorkflow(taskId, "v3 ready", '"draft-7"');
  const published = calls[0]!;
  expect(published.path).toBe(`${root}/tasks/${taskId}/workflow/versions`);
  expect(published.init.method).toBe("POST");
  expect(published.mutating).toBe(true);
  expect(headersOf(published).get("If-Match")).toBe('"draft-7"');
  // 图只能来自服务端草稿 head：正文里出现 graph 就说明前端在偷偷改图。
  expect(Object.keys(bodyOf(published)).sort()).toEqual(["message", "schema"]);
  expect(bodyOf(published).message).toBe("v3 ready");
});

it("omits absent paging parameters instead of sending blank cursors", async () => {
  const { client, calls } = recording(() => json({ items: [], next_cursor: null, has_more: false }));
  await client.workflowVersions(taskId);
  expect(calls[0]!.path).toBe(`${root}/tasks/${taskId}/workflow/versions`);
  await client.workflowVersions(taskId, { limit: 20, cursor: "c2" });
  const url = new URL(calls[1]!.path, "http://localhost");
  expect(url.searchParams.get("limit")).toBe("20");
  expect(url.searchParams.get("cursor")).toBe("c2");
});

it("reads a single published version and the node catalogue from the task scope", async () => {
  const { client, calls } = recording();
  await client.workflowVersion(taskId, versionId);
  await client.workflowCapabilities(taskId);
  expect(calls[0]!.path).toBe(`${root}/tasks/${taskId}/workflow/versions/${versionId}`);
  expect(calls[1]!.path).toBe(`${root}/tasks/${taskId}/workflow/capabilities`);
});

it("replaces the binding through PUT with the binding ETag", async () => {
  const { client, calls } = recording();
  await client.setBinding(taskId, { schema: 1, revision_id: "f".repeat(32), workflow_version_id: versionId }, '"bind-2"');
  const written = calls[0]!;
  expect(written.path).toBe(`${root}/tasks/${taskId}/binding`);
  expect(written.init.method).toBe("PUT");
  expect(headersOf(written).get("If-Match")).toBe('"bind-2"');
  // PUT 是整体替换：没填的指针不补默认值，清空由服务端读到 null 完成。
  expect(bodyOf(written)).toEqual({ schema: 1, revision_id: "f".repeat(32), workflow_version_id: versionId });
});

it("reads a missing full input as a plain GET on the plan version", async () => {
  const { client, calls } = recording(() => json({ schema: 2, created: false, binding: null, pin: null }));
  await client.fullInput(taskId, planVersionId);
  expect(calls[0]!.path).toBe(`${root}/tasks/${taskId}/plan-versions/${planVersionId}/full-input`);
  expect(calls[0]!.mutating).toBe(false);
});

it("pins the full input with an idempotency key and no optimistic lock", async () => {
  const { client, calls } = recording();
  await client.pinFullInput(taskId, planVersionId, pin, "op-1");
  const pinned = calls[0]!;
  expect(pinned.path).toBe(`${root}/tasks/${taskId}/plan-versions/${planVersionId}/full-input`);
  expect(pinned.init.method).toBe("PUT");
  expect(pinned.mutating).toBe(true);
  expect(headersOf(pinned).get("Idempotency-Key")).toBe("op-1");
  expect(headersOf(pinned).get("If-Match")).toBeNull();
  expect(bodyOf(pinned)).toEqual({ schema: 2, pin });
});

it("filters profile listings by status through the query string", async () => {
  const { client, calls } = recording(() => json({ items: [], next_cursor: null, has_more: false }));
  await client.simulatorProfiles({ status: "active", limit: 50 });
  const url = new URL(calls[0]!.path, "http://localhost");
  expect(url.pathname).toBe(`${root}/simulator-profiles`);
  expect(url.searchParams.get("status")).toBe("active");
  expect(url.searchParams.get("limit")).toBe("50");
});

it("asks the catalogue for experimental entries only when the caller allows it", async () => {
  const { client, calls } = recording(() => json({ schema: 1, items: [] }));
  await client.simulatorCatalogue();
  await client.simulatorCatalogue(false);
  expect(new URL(calls[0]!.path, "http://localhost").searchParams.get("include_experimental")).toBe("true");
  expect(new URL(calls[1]!.path, "http://localhost").searchParams.get("include_experimental")).toBe("false");
});

it("previews a spec without persisting anything but still posts it as a mutation", async () => {
  const { client, calls } = recording(() => json({ schema: 1, valid: true, errors: [], warnings: [], clamped: [] }));
  await client.previewProfile(spec);
  const previewed = calls[0]!;
  expect(previewed.path).toBe(`${root}/simulator-profiles/preview`);
  expect(previewed.init.method).toBe("POST");
  expect(previewed.mutating).toBe(true);
  expect(bodyOf(previewed)).toEqual({ schema: 1, spec });
});

it("creates a profile with an idempotency key and no If-Match", async () => {
  const { client, calls } = recording();
  await client.createProfile({ schema: 1, name: "local-sim", display_name: "Local sim", spec, message: "first" }, "op-2");
  const created = calls[0]!;
  expect(created.path).toBe(`${root}/simulator-profiles`);
  expect(created.init.method).toBe("POST");
  expect(headersOf(created).get("Idempotency-Key")).toBe("op-2");
  expect(headersOf(created).get("If-Match")).toBeNull();
});

it("binds every profile write to the profile head ETag", async () => {
  const { client, calls } = recording();
  await client.patchProfile(profileId, { schema: 1, status: "archived" }, '"profile-4"');
  await client.addProfileVersion(profileId, { schema: 1, spec, message: "v2" }, '"profile-4"');
  await client.setProfileVersionStatus(profileId, 3, "retired", '"profile-4"');
  expect(calls.map((entry) => entry.path)).toEqual([
    `${root}/simulator-profiles/${profileId}`,
    `${root}/simulator-profiles/${profileId}/versions`,
    `${root}/simulator-profiles/${profileId}/versions/3`,
  ]);
  for (const entry of calls) {
    expect(headersOf(entry).get("If-Match")).toBe('"profile-4"');
  }
  // 版本正文靠 checksum 去重，因此不能塞幂等键。
  expect(headersOf(calls[1]!).get("Idempotency-Key")).toBeNull();
  expect(bodyOf(calls[2]!).status).toBe("retired");
});

it("re-validates a stored profile with and without an explicit version", async () => {
  const { client, calls } = recording(() => json({ schema: 1, valid: true, errors: [], warnings: [], clamped: [] }));
  await client.validateProfile(profileId);
  await client.validateProfile(profileId, 2);
  expect(calls[0]!.path).toBe(`${root}/simulator-profiles/${profileId}/validate`);
  // 无正文的 POST 不能被降级成 GET，也不能带上空的 Content-Type。
  expect(calls[0]!.init.method).toBe("POST");
  expect(calls[0]!.init.body).toBeUndefined();
  expect(calls[0]!.mutating).toBe(true);
  expect(new URL(calls[1]!.path, "http://localhost").searchParams.get("version")).toBe("2");
});

it("posts the preflight against the design and keeps the created_run answer", async () => {
  const { client, calls } = recording(() => json({
    schema: 1, state: "ready", task_id: taskId, design_id: designId, plan_version_id: planVersionId,
    plan_version: 4, plan_checksum: "sha256:x", revision_id: "", created_run: false, stages: [],
    blockers: [], warnings: [],
  }));
  const preview = await client.verificationPreview(designId, {
    schema: 1, task_id: taskId, plan_version_id: planVersionId, design_revision_id: "f".repeat(32),
  });
  expect(calls[0]!.path).toBe(`${root}/designs/${designId}/verification-previews`);
  expect(calls[0]!.init.method).toBe("POST");
  expect(preview.body.created_run).toBe(false);
  expect(preview.body.revision_id).toBe("");
});

it("url-encodes scope segments and resource identifiers before building paths", async () => {
  const calls: Call[] = [];
  const transport: IdeTransport = async (path, init = {}, mutating = false) => {
    calls.push({ path, init, mutating });
    return json({});
  };
  const odd = bindIdeVerification(transport, { tenant: "ac me", project: "p/j", workspace: "w k" });
  await odd.workflowDraft("t 1");
  await odd.simulatorProfiles({});
  await odd.setBinding("t 1", { schema: 1, revision_id: "f".repeat(32) }, '"bind-1"');
  expect(calls[0]!.path).toBe("/api/v3/workspaces/ac%20me/p%2Fj/w%20k/tasks/t%201/workflow/draft");
  expect(calls[1]!.path).toBe("/api/v3/workspaces/ac%20me/p%2Fj/w%20k/simulator-profiles");
  // 路径里不能出现未转义的斜杠，否则 Id 会跳到别的资源上。
  expect(calls.every((entry) => !entry.path.includes("p/j"))).toBe(true);
});
