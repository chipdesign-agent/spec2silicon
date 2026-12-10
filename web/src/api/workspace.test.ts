/**
 * workspace.ts 单元测试：工作区绑定客户端的 URL 构造与方法覆盖。
 *
 * 重点：bindWorkspace 把 scope 三元组编进 URL 前缀，所有方法都走同一套传输层。
 * 不测后端行为，只测前端客户端的请求形状与返回值解析。
 */
import { describe, expect, it, vi } from "vitest";

import { bindWorkspace, parseAgentTrace, type SpaceRefV3 } from "./workspace";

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

describe("bindWorkspace URL construction", () => {
  it("prefixes all requests with the workspace path", async () => {
    const { calls, transport } = mockTransport(() => json({ items: [] }));
    const ws = bindWorkspace(transport, SCOPE);

    await ws.designs();

    expect(calls).toHaveLength(1);
    expect(calls[0].url.pathname).toBe(`${ROOT}/designs`);
  });

  it("encodes scope segments individually", async () => {
    const special: SpaceRefV3 = { tenant: "a/b", project: "c d", workspace: "e&f" };
    const { calls, transport } = mockTransport(() => json({ items: [] }));
    const ws = bindWorkspace(transport, special);

    await ws.designs();

    const encoded = calls[0].url.pathname;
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

    expect(calls[0].method).toBe("POST");
    expect(calls[0].url.pathname).toBe(`${ROOT}/designs`);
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

    expect(calls[0].method).toBe("POST");
    expect(calls[0].headers.get("Idempotency-Key")).toBe("idem-key-123");
  });
});

describe("bindWorkspace run operations", () => {
  it("cancel POSTs to /runs/{id}/cancel", async () => {
    const { calls, transport } = mockTransport(() => json({ run_id: "run-1", state: "CANCELING" }));
    const ws = bindWorkspace(transport, SCOPE);

    await ws.cancel("run-1");

    expect(calls[0].method).toBe("POST");
    expect(calls[0].url.pathname).toBe(`${ROOT}/runs/run-1/cancel`);
  });

  it("runs lists with limit", async () => {
    const { calls, transport } = mockTransport(() => json([]));
    const ws = bindWorkspace(transport, SCOPE);

    await ws.runs();

    expect(calls[0].url.pathname).toBe(`${ROOT}/runs`);
    expect(calls[0].url.searchParams.get("limit")).toBe("100");
  });
});

describe("parseAgentTrace validation", () => {
  const validRunId = "a".repeat(32);
  const validId = "b".repeat(32);
  const validDigest = "sha256:" + "c".repeat(64);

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
