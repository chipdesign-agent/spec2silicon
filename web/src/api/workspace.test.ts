/**
 * workspace.ts 单元测试：工作区绑定客户端的 URL 构造与方法覆盖。
 *
 * 重点：bindWorkspace 把 scope 三元组编进 URL 前缀，所有方法都走同一套传输层。
 * 不测后端行为，只测前端客户端的请求形状与返回值解析。
 */
import { describe, expect, it, vi } from "vitest";

import { bindWorkspace, parseAgentTrace } from "./workspace";
import type { SpaceRefV3 } from "./enterprise";

const SCOPE: SpaceRefV3 = { tenant: "acme", project: "chip", workspace: "main" };
const ROOT = `/api/v3/workspaces/${SCOPE.tenant}/${SCOPE.project}/${SCOPE.workspace}`;

function json(body: unknown, status = 200, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json", ...headers },
  });
}

interface Call {
  method: string;
  url: URL;
  headers: Headers;
  body: unknown;
}

function mockTransport(handler: (call: Call) => Response) {
  const calls: Call[] = [];
  const getJson = vi.fn(async (path: string) => {
    const url = new URL(path, "http://localhost");
    const call: Call = { method: "GET", url, headers: new Headers(), body: null };
    calls.push(call);
    const response = handler(call);
    return response.json();
  });
  const mutateWithHeaders = vi.fn(async (method: string, path: string, body: unknown, extra: Record<string, string>) => {
    const url = new URL(path, "http://localhost");
    const call: Call = { method, url, headers: new Headers(extra), body };
    calls.push(call);
    const response = handler(call);
    return response.json();
  });
  const download = vi.fn(async (path: string, name: string) => {
    const url = new URL(path, "http://localhost");
    const call: Call = { method: "GET", url, headers: new Headers(), body: null };
    calls.push(call);
    handler(call);
    return { blob: new Blob(["fixture"]), filename: name, checksum: null, version: null };
  });
  return { calls, transport: { getJson, mutateWithHeaders, download } };
}

/**
 * 下标读取在 `noUncheckedIndexedAccess` 下是「可能没有」；在测试里它只能意味着
 * 请求根本没发出去，那就直接报错，不要让断言去兼容一个不存在的调用。
 */
function recorded(calls: readonly Call[], index: number): Call {
  const call = calls[index];
  if (!call) throw new Error(`no request recorded at index ${index}`);
  return call;
}

describe("bindWorkspace URL construction", () => {
  it("prefixes all requests with the workspace path", async () => {
    const { calls, transport } = mockTransport(() => json({ items: [] }));
    const ws = bindWorkspace(transport, SCOPE);

    await ws.designs();

    expect(calls).toHaveLength(1);
    expect(recorded(calls, 0).url.pathname).toBe(`${ROOT}/designs`);
  });

  it("requests the workspace task index with server filters and signed cursor", async () => {
    const { calls, transport } = mockTransport(() => json({
      items: [], total: 0, next_cursor: null, has_more: false, complete: true,
      filters: { design_id: "d".repeat(32), include_archived: true, limit: 25 },
    }));
    const ws = bindWorkspace(transport, SCOPE);

    await ws.workspaceTasks({
      design_id: "d".repeat(32), include_archived: true, limit: 25, cursor: "signed-token",
    });

    const request = recorded(calls, 0);
    expect(request.url.pathname).toBe(`${ROOT}/tasks`);
    expect(Object.fromEntries(request.url.searchParams)).toEqual({
      design_id: "d".repeat(32), include_archived: "true", limit: "25", cursor: "signed-token",
    });
  });

  it("encodes scope segments individually", async () => {
    const special: SpaceRefV3 = { tenant: "a/b", project: "c d", workspace: "e&f" };
    const { calls, transport } = mockTransport(() => json({ items: [] }));
    const ws = bindWorkspace(transport, special);

    await ws.designs();

    const encoded = recorded(calls, 0).url.pathname;
    expect(encoded).toContain("a%2Fb");
    expect(encoded).toContain("c%20d");
    expect(encoded).toContain("e%26f");
  });

  it("overview hits the right endpoint", async () => {
    const overview = { designs: 3, revisions: 10, runs: 5, active_runs: 1, confirmed_passed: 4, confirmed_failed: 0, success_rate: 1.0, in_progress: [], recent_failures: [], recent_results: [] };
    const { transport } = mockTransport(() => json(overview));
    const ws = bindWorkspace(transport, SCOPE);

    const result = await ws.overview();

    expect(result).toEqual(overview);
  });
});

describe("bindWorkspace design lifecycle", () => {
  it("createDesign POSTs to /designs", async () => {
    const created = { design_id: "abc", design_key: "fifo", display_name: "FIFO", head_revision_id: null, head_seq: 0, draft_version: 0, top_module: "fifo_top", head: null };
    const { calls, transport } = mockTransport(() => json(created));
    const ws = bindWorkspace(transport, SCOPE);

    const result = await ws.createDesign({ design_key: "fifo", display_name: "FIFO", top_module: "fifo_top" });

    expect(recorded(calls, 0).method).toBe("POST");
    expect(recorded(calls, 0).url.pathname).toBe(`${ROOT}/designs`);
    expect(result).toEqual(created);
  });

  it("submit sends idempotency key", async () => {
    const run = { run_id: "run-1", scope: SCOPE, design_id: "d", design_revision_id: "r", snapshot_hash: "h", binding_checksum: "b", workflow_id: "w", workflow_version: 1, workflow_sha256: "s", spec: { runtime_profile: "sim", runtime_profile_version: 1, requested_resources: { cpus: 1, memory_mib: 512, timeout_s: 300 }, approved_resources: { cpus: 1, memory_mib: 512, timeout_s: 300 } }, state: "QUEUED", generation: 1, created_at: "2026-01-01T00:00:00Z", manifest: null, finished_at: null };
    const { calls, transport } = mockTransport(() => json({ run, created: true }));
    const ws = bindWorkspace(transport, SCOPE);

    await ws.submit("design-id", {
      design_revision_id: "rev",
      profile: "simulation",
      profile_version: 1,
      top_module: null,
      resources: { cpus: 1, memory_mib: 512, timeout_s: 300 },
      accept_clamp: true,
    }, "idem-key-123");

    expect(recorded(calls, 0).method).toBe("POST");
    expect(recorded(calls, 0).headers.get("Idempotency-Key")).toBe("idem-key-123");
  });
});

describe("bindWorkspace run operations", () => {
  it("cancel POSTs to /runs/{id}/cancel", async () => {
    const { calls, transport } = mockTransport(() => json({ run_id: "run-1", state: "CANCELING" }));
    const ws = bindWorkspace(transport, SCOPE);

    await ws.cancel("run-1");

    expect(recorded(calls, 0).method).toBe("POST");
    expect(recorded(calls, 0).url.pathname).toBe(`${ROOT}/runs/run-1/cancel`);
  });

  it("runs sends server-side filters and reads back the paginated envelope", async () => {
    const design = "d".repeat(32);
    const { calls, transport } = mockTransport(() => json({
      items: [], next_cursor: null, has_more: false, count: 0, total: 0, complete: true,
      filters: { states: ["FAILED"], design_id: design, workflow_id: null, query: null, order: "newest", limit: 50 },
    }));
    const ws = bindWorkspace(transport, SCOPE);

    await ws.runs({ states: ["FAILED", "TIMEOUT"], design_id: design, workflow_id: "managed-simulation", q: "fifo", order: "oldest" });

    expect(recorded(calls, 0).url.pathname).toBe(`${ROOT}/runs`);
    expect(recorded(calls, 0).url.searchParams.getAll("states")).toEqual(["FAILED", "TIMEOUT"]);
    expect(recorded(calls, 0).url.searchParams.get("design_id")).toBe(design);
    expect(recorded(calls, 0).url.searchParams.get("workflow_id")).toBe("managed-simulation");
    expect(recorded(calls, 0).url.searchParams.get("q")).toBe("fifo");
    expect(recorded(calls, 0).url.searchParams.get("order")).toBe("oldest");
    expect(recorded(calls, 0).url.searchParams.get("limit")).toBe("50");
    // 空条件不得往查询串里灌噪声：服务端对未知参数只会忽略，留在那里会变成假过滤。
    expect(recorded(calls, 0).url.searchParams.has("cursor")).toBe(false);

    await ws.runs();
    expect(recorded(calls, 1).url.searchParams.get("order")).toBe("newest");
    expect(recorded(calls, 1).url.searchParams.has("states")).toBe(false);
    expect(recorded(calls, 1).url.searchParams.has("design_id")).toBe(false);
  });

  it("runs forwards the server cursor and reports a truncated page", async () => {
    const { calls, transport } = mockTransport(() => json({
      items: [], next_cursor: "opaque", has_more: true, count: 0, total: 120, complete: false,
      filters: { states: [], design_id: null, workflow_id: null, query: null, order: "newest", limit: 50 },
    }));
    const ws = bindWorkspace(transport, SCOPE);

    const page = await ws.runs({ cursor: "opaque" });

    expect(recorded(calls, 0).url.searchParams.get("cursor")).toBe("opaque");
    expect(page.has_more).toBe(true);
    expect(page.complete).toBe(false);
    expect(page.total).toBe(120);
  });
});

describe("bindWorkspace notification feed", () => {
  const run = "c".repeat(32);

  it("notifications sends server-side kind filtering and reads back the envelope", async () => {
    const { calls, transport } = mockTransport(() => json({
      items: [], next_cursor: null, has_more: false, count: 0, total: 0,
      filters: { kinds: ["debug_updated", "patch_proposed"], run_id: run, limit: 20 },
      available_kinds: ["debug_updated", "patch_proposed"], retention_days: 7, complete: true,
    }));
    const ws = bindWorkspace(transport, SCOPE);

    const page = await ws.notifications({ kinds: ["patch_proposed", "debug_updated"], run_id: run, limit: 20 });

    expect(recorded(calls, 0).url.pathname).toBe(`${ROOT}/notifications`);
    expect(recorded(calls, 0).url.searchParams.getAll("kinds")).toEqual(["patch_proposed", "debug_updated"]);
    expect(recorded(calls, 0).url.searchParams.get("run_id")).toBe(run);
    expect(recorded(calls, 0).url.searchParams.get("limit")).toBe("20");
    expect(page.available_kinds).toEqual(["debug_updated", "patch_proposed"]);
    expect(page.retention_days).toBe(7);
    // 空条件不得往查询串里灌噪声：服务端会把它当成一个真实过滤。
    expect(recorded(calls, 0).url.searchParams.has("cursor")).toBe(false);

    await ws.notifications();
    expect(recorded(calls, 1).url.searchParams.has("kinds")).toBe(false);
    expect(recorded(calls, 1).url.searchParams.has("run_id")).toBe(false);
    expect(recorded(calls, 1).url.searchParams.get("limit")).toBe("50");
  });

  it("notifications forwards the signed cursor and keeps the truncation flag", async () => {
    const { calls, transport } = mockTransport(() => json({
      items: [], next_cursor: "signed", has_more: true, count: 3, total: 140,
      filters: { kinds: [], run_id: null, limit: 50 }, available_kinds: [], retention_days: 7, complete: false,
    }));
    const ws = bindWorkspace(transport, SCOPE);

    const page = await ws.notifications({ cursor: "signed" });

    expect(recorded(calls, 0).url.searchParams.get("cursor")).toBe("signed");
    expect(page).toMatchObject({ has_more: true, complete: false, total: 140 });
  });
});

describe("parseAgentTrace validation", () => {
  const validRunId = "a".repeat(32);

  it("rejects when run_id doesn't match", () => {
    expect(() => parseAgentTrace({ run_id: "wrong", entries: [], parent: null, debug: null }, validRunId)).toThrow();
  });

  it("accepts minimal valid trace", () => {
    const trace = { run_id: validRunId, entries: [], parent: null, debug: null };
    const result = parseAgentTrace(trace, validRunId);
    expect(result.run_id).toBe(validRunId);
    expect(result.entries).toEqual([]);
  });

  it("rejects non-array entries", () => {
    expect(() => parseAgentTrace({ run_id: validRunId, entries: "bad", parent: null, debug: null }, validRunId)).toThrow();
  });

  it("rejects entries exceeding limit", () => {
    const tooMany = Array.from({ length: 65 }, () => ({}));
    expect(() => parseAgentTrace({ run_id: validRunId, entries: tooMany, parent: null, debug: null }, validRunId)).toThrow();
  });
});
