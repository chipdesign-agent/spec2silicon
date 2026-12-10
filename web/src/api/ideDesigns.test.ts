import { expect, it, vi } from "vitest";

import { createEnterpriseClient } from "./enterprise";
import { IDE_MEDIA_TYPE, bindIdeDesigns, type IdeSourceDraft, type IdeTransport } from "./ideDesigns";
import type { StructureDocument } from "../lib/blockdiagram/structure";

const scope = { tenant: "tenant", project: "project", workspace: "main" };
const root = "/api/v3/workspaces/tenant/project/main";
const designId = "d".repeat(32);
const importId = "e".repeat(32);
const revisionId = "f".repeat(32);
const otherRevisionId = "9".repeat(32);
const generationId = "g".repeat(32);

/** 结构草稿的契约与画布文档一致，这里只需要一个空图来验证请求构造。 */
const structureDoc: StructureDocument = {
  schema: "rtl-structure@1",
  design_id: designId,
  presence: "present",
  blocks: {},
  nets: {},
  block_order: [],
  net_order: [],
  cursor: { block: 0, net: 0 },
};

function structureViewBody(version: number) {
  return {
    schema: 1,
    design_id: designId,
    structure_version: version,
    checksum: `sha256:${"c".repeat(64)}`,
    semantic_checksum: `sha256:${"d".repeat(64)}`,
    updated_by: "user:fixture",
    updated_at: "2026-01-02T00:00:00Z",
    draft: structureDoc,
  };
}

function json(body: unknown, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { "Content-Type": "application/json", ...headers },
  });
}

function recording(handler: (path: string, init: RequestInit) => Response) {
  const calls: { path: string; init: RequestInit; mutating: boolean }[] = [];
  const transport: IdeTransport = async (path, init = {}, mutating = false) => {
    calls.push({ path, init, mutating });
    return handler(path, init);
  };
  return { transport, calls };
}

it("builds the list query from the filters the caller actually set", async () => {
  const { transport, calls } = recording(() => json({ items: [], next_cursor: null, has_more: false, count: 0 }));
  await bindIdeDesigns(transport, scope).listDesigns({ q: "fifo top", status: "all", sort: "head_seq:asc", limit: 5 });
  const url = new URL(calls[0]!.path, "http://localhost");
  expect(url.pathname).toBe(`${root}/designs`);
  expect(url.searchParams.get("q")).toBe("fifo top");
  expect(url.searchParams.get("status")).toBe("all");
  expect(url.searchParams.get("sort")).toBe("head_seq:asc");
  expect(url.searchParams.get("limit")).toBe("5");
  expect(url.searchParams.has("cursor")).toBe(false);
  expect(calls[0]!.mutating).toBe(false);
});

it("omits empty filters instead of sending blank query parameters", async () => {
  const { transport, calls } = recording(() => json({ items: [], next_cursor: null, has_more: false, count: 0 }));
  await bindIdeDesigns(transport, scope).listDesigns({});
  expect(calls[0]!.path).toBe(`${root}/designs`);
});

it("sends the declared source precondition together with its If-Match on import apply", async () => {
  const body = { schema: 1 as const, source: { version: 3, checksum: `sha256:${"a".repeat(64)}` }, entry_file: "rtl/top.sv", overwrite: true };
  const { transport, calls } = recording(() => json({
    schema: 1, design_id: designId, import_id: importId, applied: ["rtl/top.sv"],
    source_version: 4, source_checksum: `sha256:${"b".repeat(64)}`,
  }));
  const applied = await bindIdeDesigns(transport, scope).importApply(designId, importId, body, '"ide-v1-tag"', "key-1");
  const call = calls[0]!;
  expect(call.path).toBe(`${root}/designs/${designId}/imports/${importId}/apply`);
  expect(call.mutating).toBe(true);
  const headers = new Headers(call.init.headers);
  expect(headers.get("If-Match")).toBe('"ide-v1-tag"');
  expect(headers.get("Idempotency-Key")).toBe("key-1");
  expect(headers.get("Content-Type")).toBe("application/json");
  expect(JSON.parse(String(call.init.body))).toEqual(body);
  expect(applied.body.source_version).toBe(4);
});

it("uploads the archive as raw bytes and reads the preview ETag", async () => {
  const archive = new Blob([new Uint8Array([1, 2, 3])], { type: "application/zip" });
  const { transport, calls } = recording(() => json({
    schema: 1, design_id: designId, import_id: importId, zip_checksum: `sha256:${"c".repeat(64)}`, zip_size: 3,
    files: [{ path: "rtl/top.sv", role: "source", size_bytes: 3, checksum: `sha256:${"d".repeat(64)}` }],
    entry_suggestion: "rtl/top.sv", total_bytes: 3, conflicts: [], warnings: [],
  }, { ETag: '"ide-v1-preview"' }));
  const preview = await bindIdeDesigns(transport, scope).importPreview(designId, archive);
  expect(calls[0]!.init.body).toBe(archive);
  expect(new Headers(calls[0]!.init.headers).get("Content-Type")).toBe("application/zip");
  expect(preview.etag).toBe('"ide-v1-preview"');
  expect(preview.body.entry_suggestion).toBe("rtl/top.sv");
});

it("exports a fixed revision and prefers the server filename", async () => {
  const { transport, calls } = recording(() => new Response("zip-bytes", {
    status: 200,
    headers: { "Content-Type": "application/zip", "Content-Disposition": 'attachment; filename="design-export.zip"' },
  }));
  const file = await bindIdeDesigns(transport, scope).exportRevision(designId, "f".repeat(32));
  expect(calls[0]!.path).toBe(`${root}/designs/${designId}/exports?revision_id=${"f".repeat(32)}`);
  expect(file.filename).toBe("design-export.zip");
  expect(await file.blob.text()).toBe("zip-bytes");
});

it("pages revisions with only the parameters the caller set", async () => {
  const { transport, calls } = recording(() => json({ items: [], next_cursor: null, has_more: false, count: 0 }));
  const ide = bindIdeDesigns(transport, scope);
  await ide.revisions(designId, { limit: 20 });
  await ide.revisions(designId, { cursor: "signed-cursor" });
  await ide.revisions(designId);
  const [first, second, third] = calls.map((call) => new URL(call.path, "http://localhost"));
  expect(first!.pathname).toBe(`${root}/designs/${designId}/revisions`);
  expect(first!.searchParams.get("limit")).toBe("20");
  expect(first!.searchParams.has("cursor")).toBe(false);
  expect(second!.searchParams.get("cursor")).toBe("signed-cursor");
  expect(second!.searchParams.has("limit")).toBe(false);
  expect(third!.search).toBe("");
  expect(calls.every((call) => call.mutating === false)).toBe(true);
});

it("requests the diff between exactly the two revisions the caller chose", async () => {
  // 响应体不参与断言：这里只验证请求构造，读回的类型由页面测试覆盖。
  const { transport, calls } = recording(() => json({}));
  await bindIdeDesigns(transport, scope).revisionDiff(designId, revisionId, otherRevisionId);
  expect(calls[0]!.path).toBe(`${root}/designs/${designId}/revisions/${revisionId}/diff/${otherRevisionId}`);
  expect(calls[0]!.init.method ?? "GET").toBe("GET");
  expect(calls[0]!.mutating).toBe(false);
});

it("previews a restore as a bodyless write and returns the ETag that must be replayed", async () => {
  const { transport, calls } = recording(() => json({
    schema: 1, design_id: designId, revision_id: revisionId, current: {}, target_source: {}, target_structure: null,
    requires_legacy_absent_confirmation: false,
  }, { ETag: '"restore-etag"' }));
  const result = await bindIdeDesigns(transport, scope).restorePreview(designId, revisionId);
  expect(calls[0]!.path).toBe(`${root}/designs/${designId}/revisions/${revisionId}/restore-preview`);
  expect(calls[0]!.init.method).toBe("POST");
  expect(calls[0]!.init.body).toBeUndefined();
  expect(calls[0]!.mutating).toBe(true);
  expect(new Headers(calls[0]!.init.headers).get("Content-Type")).toBeNull();
  expect(result.etag).toBe('"restore-etag"');
});

it("sends the restore preconditions with the preview ETag and an idempotency key", async () => {
  const body = {
    schema: 1 as const,
    source: { version: 3, checksum: `sha256:${"a".repeat(64)}` },
    structure: { version: 2, checksum: `sha256:${"b".repeat(64)}` },
    confirmation: true,
    accept_legacy_absent: false,
  };
  const { transport, calls } = recording(() => json({ schema: 1, design_id: designId, restored_from: revisionId, drafts: {} }));
  const view = await bindIdeDesigns(transport, scope).restore(designId, revisionId, body, '"restore-etag"', "key-2");
  const call = calls[0]!;
  expect(call.path).toBe(`${root}/designs/${designId}/revisions/${revisionId}/restore`);
  expect(call.mutating).toBe(true);
  const headers = new Headers(call.init.headers);
  expect(headers.get("If-Match")).toBe('"restore-etag"');
  expect(headers.get("Idempotency-Key")).toBe("key-2");
  expect(JSON.parse(String(call.init.body))).toEqual(body);
  expect(view.body.restored_from).toBe(revisionId);
});

it("reads a file from the draft, and from a revision when the caller pins one", async () => {
  const { transport, calls } = recording(() => json({ schema: 1 }));
  const ide = bindIdeDesigns(transport, scope);
  await ide.file(designId, "rtl/fifo top.sv");
  await ide.file(designId, "rtl/fifo top.sv", revisionId);
  const [draftRead, revisionRead] = calls.map((call) => new URL(call.path, "http://localhost"));
  // 逻辑路径必须逐段转义：斜杠保持为路径分隔符，空格不能漏。
  expect(draftRead!.pathname).toBe(`${root}/designs/${designId}/files/rtl/fifo%20top.sv`);
  expect(draftRead!.search).toBe("");
  expect(revisionRead!.pathname).toBe(`${root}/designs/${designId}/files/rtl/fifo%20top.sv`);
  expect(revisionRead!.searchParams.get("revision_id")).toBe(revisionId);
  expect(calls.every((call) => call.mutating === false)).toBe(true);
});

it("writes files with the precondition the caller declared and never invents one", async () => {
  const { transport, calls } = recording(() => json({ schema: 1, source_version: 4 }));
  const ide = bindIdeDesigns(transport, scope);
  await ide.putFile(designId, "rtl/top.sv", { schema: 1, text: "module top;\nendmodule\n", role: "source" }, '"file-etag"');
  await ide.renameFile(designId, "rtl/top.sv", "rtl/main.sv", '"file-etag"');
  await ide.deleteFile(designId, "rtl/main.sv", '"file-etag"');
  const [put, patch, remove] = calls;
  expect(put!.path).toBe(`${root}/designs/${designId}/files/rtl/top.sv`);
  expect(put!.init.method).toBe("PUT");
  expect(new Headers(put!.init.headers).get("If-Match")).toBe('"file-etag"');
  expect(JSON.parse(String(put!.init.body))).toEqual({ schema: 1, text: "module top;\nendmodule\n", role: "source" });
  expect(patch!.init.method).toBe("PATCH");
  expect(JSON.parse(String(patch!.init.body))).toEqual({ schema: 1, target: "rtl/main.sv" });
  expect(remove!.init.method).toBe("DELETE");
  expect(remove!.init.body).toBeUndefined();
  expect(calls.every((call) => call.mutating === true)).toBe(true);
  expect(calls.every((call) => new Headers(call.init.headers).get("If-Match") === '"file-etag"')).toBe(true);
});

it("writes the whole draft back with its own If-Match", async () => {
  // 整草稿回写必须携带刚读到的完整清单：客户端不能只发自己关心的字段。
  const draft: IdeSourceDraft = {
    schema: 4,
    design_id: designId,
    base_revision_id: null,
    top_module: "top",
    entry_file: "rtl/a.sv",
    files: [{
      path: "rtl/a.sv", role: "source", size_bytes: 3, file_digest: `sha256:${"1".repeat(64)}`,
      artifact: { uri: "memory://source" },
    }],
    compile_order: ["rtl/a.sv", "rtl/b.sv"],
    include_dirs: ["."],
    parameters: { DEPTH: 16 },
    declared_ports: null,
    constraints: [],
    design_configuration: { verification_package: "basic" },
    generation: [],
    assets: [],
    legacy_toolchain: null,
  };
  const { transport, calls } = recording(() => json({ schema: 1, source_version: 7 }));
  const saved = await bindIdeDesigns(transport, scope).saveSourceDraft(designId, draft, '"draft-etag"');
  const call = calls[0]!;
  expect(call.path).toBe(`${root}/designs/${designId}/draft`);
  expect(call.init.method).toBe("PUT");
  expect(new Headers(call.init.headers).get("If-Match")).toBe('"draft-etag"');
  expect(JSON.parse(String(call.init.body))).toEqual(draft);
  expect(saved.body.source_version).toBe(7);
});

it("reads the structure draft and hands back the ETag that a save must replay", async () => {
  const { transport, calls } = recording(() => json(structureViewBody(2), { ETag: '"structure-etag-1"' }));
  const view = await bindIdeDesigns(transport, scope).structureDraft(designId);
  expect(calls[0]!.path).toBe(`${root}/designs/${designId}/structure/draft`);
  expect(calls[0]!.mutating).toBe(false);
  expect(view.etag).toBe('"structure-etag-1"');
  expect(view.body.draft.schema).toBe("rtl-structure@1");
});

it("writes the raw structure document back instead of the view wrapper", async () => {
  const { transport, calls } = recording(() => json(structureViewBody(3), { ETag: '"structure-etag-2"' }));
  const saved = await bindIdeDesigns(transport, scope).saveStructureDraft(designId, structureDoc, '"structure-etag-1"');
  const call = calls[0]!;
  expect(call.path).toBe(`${root}/designs/${designId}/structure/draft`);
  expect(call.init.method).toBe("PUT");
  expect(call.mutating).toBe(true);
  const headers = new Headers(call.init.headers);
  expect(headers.get("If-Match")).toBe('"structure-etag-1"');
  expect(headers.get("Content-Type")).toBe("application/json");
  // version/checksum 是服务端算的，回写体只能有文档自己的键。
  expect(JSON.parse(String(call.init.body))).toEqual(structureDoc);
  expect(saved.etag).toBe('"structure-etag-2"');
  expect(saved.body.structure_version).toBe(3);
});

it("validates the saved structure with a bodyless POST", async () => {
  const { transport, calls } = recording(() => json({
    schema: 1, design_id: designId, ok: true, diagnostics: [],
    source: { version: 5, checksum: `sha256:${"e".repeat(64)}` },
    structure: { version: 2, checksum: `sha256:${"c".repeat(64)}` },
    structure_semantic_checksum: `sha256:${"d".repeat(64)}`,
  }));
  const result = await bindIdeDesigns(transport, scope).validateStructure(designId);
  const call = calls[0]!;
  expect(call.path).toBe(`${root}/designs/${designId}/structure/validate`);
  expect(call.init.method).toBe("POST");
  expect(call.init.body).toBeUndefined();
  expect(new Headers(call.init.headers).get("Content-Type")).toBeNull();
  expect(call.mutating).toBe(true);
  expect(result.body.ok).toBe(true);
});

it("sends the generation requirement with its idempotency key and no source precondition", async () => {
  const { transport, calls } = recording(() => json({
    schema: 1, design_id: designId, generation_id: generationId, generator_version: "generator-3",
    source: { version: 5, checksum: `sha256:${"e".repeat(64)}` },
    structure: { version: 2, checksum: `sha256:${"c".repeat(64)}` },
    structure_semantic_checksum: `sha256:${"d".repeat(64)}`,
    files: [], entry_suggestion: null, checks: [], warnings: [], conflicts: [],
    provenance: "llm", model: "fixture-model", spec_source: "requirement", attempts: 1,
  }));
  const preview = await bindIdeDesigns(transport, scope).generate(designId, "Derive the FIFO top from b1/b2.", "key-gen");
  const call = calls[0]!;
  expect(call.path).toBe(`${root}/designs/${designId}/generate`);
  expect(call.init.method).toBe("POST");
  // 需求文本必须原样送达：要不要裁剪空白、怎么拼提示语都是页面的事，API 层不得重排它。
  expect(JSON.parse(String(call.init.body))).toEqual({ schema: 1, requirement: "Derive the FIFO top from b1/b2." });
  const headers = new Headers(call.init.headers);
  expect(headers.get("Idempotency-Key")).toBe("key-gen");
  // 生成读的是服务端已保存的双草稿，客户端不得自行声明一个 If-Match 去锁定版本。
  expect(headers.get("If-Match")).toBeNull();
  expect(call.mutating).toBe(true);
  expect(preview.body.generation_id).toBe(generationId);
});

it("re-reads one generation by id as a plain GET", async () => {
  const { transport, calls } = recording(() => json({ schema: 1, generation_id: generationId }));
  const ide = bindIdeDesigns(transport, scope);
  await ide.generation(designId, generationId);
  expect(calls[0]!.path).toBe(`${root}/designs/${designId}/generations/${generationId}`);
  expect(calls[0]!.init.method ?? "GET").toBe("GET");
  expect(calls[0]!.mutating).toBe(false);
});

it("applies a preview with the source ETag and its own idempotency key", async () => {
  const body = {
    schema: 1 as const,
    generation_id: generationId,
    source: { version: 5, checksum: `sha256:${"e".repeat(64)}` },
    structure: { version: 2, checksum: `sha256:${"c".repeat(64)}` },
    entry_file: "rtl/top.sv",
    overwrite: false,
  };
  const { transport, calls } = recording(() => json({
    schema: 1, design_id: designId, generation_id: generationId,
    applied: ["rtl/top.sv"], replaced: [], divergent: [],
    source_version: 6, source_checksum: `sha256:${"b".repeat(64)}`,
  }));
  const applied = await bindIdeDesigns(transport, scope).applyGeneration(designId, body, '"source-etag-9"', "key-apply");
  const call = calls[0]!;
  expect(call.path).toBe(`${root}/designs/${designId}/generation-applications`);
  expect(call.mutating).toBe(true);
  const headers = new Headers(call.init.headers);
  expect(headers.get("If-Match")).toBe('"source-etag-9"');
  expect(headers.get("Idempotency-Key")).toBe("key-apply");
  // 前置条件由请求体声明，If-Match 必须与它同源，所以两者都得原样送达。
  expect(JSON.parse(String(call.init.body))).toEqual(body);
  expect(applied.body.source_version).toBe(6);
});

it("keeps the IDE Accept and surfaces server errors through the shared transport", async () => {
  const fetchImpl = vi.fn<typeof fetch>(async () => new Response(
    JSON.stringify({ code: "CONFIGURATION_ERROR", message: "no cursor key" }),
    { status: 500, headers: { "Content-Type": "application/json" } },
  ));
  const client = createEnterpriseClient({ fetchImpl });
  await expect(client.ide(scope).templates()).rejects.toMatchObject({ status: 500, code: "CONFIGURATION_ERROR" });
  const headers = new Headers(fetchImpl.mock.calls[0]![1]?.headers);
  expect(headers.get("Accept")).toBe(IDE_MEDIA_TYPE);
});
