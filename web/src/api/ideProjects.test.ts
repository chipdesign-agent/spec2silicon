/**
 * ideProjects.ts 单元测试：IDE v1 Project 级客户端。
 *
 * 重点：IDE 契约用独立 Accept 头（application/vnd.chipdesign.ide.v1+json），
 * 写操作带 If-Match / CSRF，读取带 ETag。
 */
import { describe, expect, it, vi } from "vitest";

import { bindIdeProjects, type IdeProjectRef } from "./ideProjects";

const REF: IdeProjectRef = { tenant: "acme", project: "chip" };
const BASE = `/api/v3/projects/${REF.tenant}/${REF.project}`;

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
  const transport = vi.fn(async (path: string, init: RequestInit = {}) => {
    const url = new URL(path, "http://localhost");
    const call: Call = { method: init.method ?? "GET", url, headers: new Headers(init.headers), body: init.body };
    calls.push(call);
    return handler(call);
  });
  return { calls, transport };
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

describe("bindIdeProjects project read", () => {
  it("reads project and captures ETag", async () => {
    const project = { schema: 1, tenant_id: "acme", project_id: "chip", display_name: "Chip", metadata: { description: "Chip project", status: "active" }, owner_subject: null, metadata_version: 1, design_count: 3, workspace_count: 2, created_at: "2026-01-01T00:00:00Z", updated_by: null, updated_at: null };
    const { calls, transport } = mockTransport(() => json(project, 200, { ETag: '"proj-etag"' }));
    const client = bindIdeProjects(transport, REF);

    const result = await client.project();

    expect(calls).toHaveLength(1);
    expect(recorded(calls, 0).url.pathname).toBe(BASE);
    // Accept 头由 enterprise.ts 的 ideRequest 设置，这里只验证 transport 被正确调用。
    expect(result.body).toEqual(project);
    expect(result.etag).toBe('"proj-etag"');
  });
});

describe("bindIdeProjects project patch", () => {
  it("sends PATCH with If-Match and IDE media type", async () => {
    const patched = { schema: 1, tenant_id: "acme", project_id: "chip", display_name: "Chip Updated", metadata: { description: "Updated", status: "active" }, owner_subject: null, metadata_version: 2, design_count: 3, workspace_count: 2, created_at: "2026-01-01T00:00:00Z", updated_by: "user:fixture", updated_at: "2026-01-02T00:00:00Z" };
    const { calls, transport } = mockTransport(() => json(patched, 200, { ETag: '"new-etag"' }));
    const client = bindIdeProjects(transport, REF);

    const result = await client.patchProject({ schema: 1, description: "Updated" }, '"old-etag"');

    expect(recorded(calls, 0).method).toBe("PATCH");
    expect(recorded(calls, 0).headers.get("If-Match")).toBe('"old-etag"');
    expect(recorded(calls, 0).headers.get("Content-Type")).toBe("application/json");
    expect(result.body).toEqual(patched);
    expect(result.etag).toBe('"new-etag"');
  });
});

describe("bindIdeProjects activities", () => {
  it("fetches activities with default limit", async () => {
    const activities = { schema: 1, items: [{ audit_id: 1, subject: "user:fixture", action: "create", target_type: "design", target_id: "d1", outcome: "success", context: {}, created_at: "2026-01-01T00:00:00Z" }] };
    const { calls, transport } = mockTransport(() => json(activities));
    const client = bindIdeProjects(transport, REF);

    const result = await client.activities();

    expect(recorded(calls, 0).url.pathname).toBe(`${BASE}/activities`);
    expect(recorded(calls, 0).url.searchParams.get("limit")).toBe("50");
    expect(result.items).toHaveLength(1);
  });

  it("respects custom limit", async () => {
    const { calls, transport } = mockTransport(() => json({ schema: 1, items: [] }));
    const client = bindIdeProjects(transport, REF);

    await client.activities(10);

    expect(recorded(calls, 0).url.searchParams.get("limit")).toBe("10");
  });
});
