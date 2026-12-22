/**
 * DesignRevisionsPage：签名游标历史、Revision 详情、Diff、双草稿恢复与显式 Commit。
 *
 * 断言只落在真实请求与真实渲染上：恢复的 If-Match 必须来自预检响应，
 * 前置条件必须来自同一份预检返回的双草稿版本，不允许前端自造。
 */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { expect, it, vi } from "vitest";

import { createEnterpriseClient } from "../api/enterprise";
import { I18nProvider } from "../i18n/I18nContext";
import {
  IDE_MEDIA_TYPE,
  type IdeRevisionDiff,
  type IdeRevisionSummary,
  type IdeRevisionView,
  type IdeRestorePreview,
  type IdeSourceDraft,
  type IdeSourceDraftView,
  type IdeStructureDraftView,
} from "../api/ideDesigns";
import { DesignRevisionsPage } from "./DesignRevisionsPage";

const scope = { tenant: "tenant", project: "project", workspace: "main" };
const api = `/api/v3/workspaces/${scope.tenant}/${scope.project}/${scope.workspace}`;
const root = "/workspaces/tenant/project/main";
const designId = "d".repeat(32);
const rev1 = "1".repeat(32);
const rev2 = "2".repeat(32);
const rev3 = "3".repeat(32);
const rev4 = "4".repeat(32);
const designPath = `${api}/designs/${designId}`;
const revisionsPath = `${designPath}/revisions`;

interface Call {
  method: string;
  url: URL;
  headers: Headers;
  body: unknown;
}

function json(body: unknown, status = 200, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json", ...headers } });
}

function unexpected(call: Call): never {
  throw new Error(`Unexpected request: ${call.method} ${call.url.pathname}${call.url.search}`);
}

const source: IdeSourceDraft = {
  schema: 4,
  design_id: designId,
  base_revision_id: null,
  top_module: "fifo_top",
  entry_file: "rtl/fifo_top.sv",
  files: [{ path: "rtl/fifo_top.sv", role: "source", size_bytes: 12, file_digest: `sha256:${"e".repeat(64)}`, artifact: null }],
  compile_order: ["rtl/fifo_top.sv"],
  include_dirs: ["."],
  parameters: { DEPTH: 16 },
  declared_ports: null,
  constraints: [],
  design_configuration: { verification_package: "fifo_basic" },
  generation: [],
  assets: [],
  legacy_toolchain: null,
};

const sourceView: IdeSourceDraftView = {
  schema: 1,
  design_id: designId,
  source_version: 3,
  checksum: `sha256:${"a".repeat(64)}`,
  updated_by: "user:fixture",
  updated_at: "2026-01-02T00:00:00Z",
  draft: source,
  divergent_files: [],
};

const structureView: IdeStructureDraftView = {
  schema: 1,
  design_id: designId,
  structure_version: 2,
  checksum: `sha256:${"b".repeat(64)}`,
  semantic_checksum: `sha256:${"c".repeat(64)}`,
  updated_by: "user:fixture",
  updated_at: "2026-01-02T00:00:00Z",
  // 服务端这里的 draft 恒为 rtl-structure@1 文档，不会是 null；空图也要带完整的键。
  draft: {
    schema: "rtl-structure@1",
    design_id: designId,
    presence: "present",
    blocks: {},
    nets: {},
    block_order: [],
    net_order: [],
    cursor: { block: 0, net: 0 },
  },
};

function summary(seq: number, revisionId: string): IdeRevisionSummary {
  return {
    schema: 1,
    design_id: designId,
    revision_id: revisionId,
    seq,
    snapshot_hash: `sha256:${String(seq).repeat(64)}`,
    parent_revision_id: seq > 1 ? String(seq - 1).repeat(32) : null,
    restored_from: null,
    message: `revision ${seq}`,
    created_by: "user:fixture",
    created_at: "2026-01-01T00:00:00Z",
    top_module: "fifo_top",
    entry_file: "rtl/fifo_top.sv",
    verification_package: "fifo_basic",
    file_count: 1,
    total_bytes: 12,
    manifest_identity_required: true,
  };
}

function revisionView(seq: number, revisionId: string): IdeRevisionView {
  return {
    schema: 1,
    design_id: designId,
    revision_id: revisionId,
    seq,
    identity_schema: 2,
    snapshot_hash: `sha256:${"7".repeat(64)}`,
    parent_revision_id: null,
    message: `revision ${seq}`,
    created_by: "user:fixture",
    created_at: "2026-01-01T00:00:00Z",
    source,
    structure: null,
  };
}

const diff: IdeRevisionDiff = {
  schema: "design-revision-diff@2",
  design_id: designId,
  before: { revision_id: rev2, identity_schema: 2, snapshot_hash: `sha256:${"2".repeat(64)}` },
  after: { revision_id: rev3, identity_schema: 2, snapshot_hash: `sha256:${"3".repeat(64)}` },
  identical: false,
  files: [{
    path: "rtl/fifo_top.sv",
    change: "modified",
    before: { text: "a" },
    after: { text: "b" },
    text_changed: true,
    hunks: ["@@ -1 +1 @@\n-a\n+b\n"],
    omitted_reason: null,
  }],
  structure: {
    before_presence: "present",
    after_presence: "legacy_absent",
    semantic_changed: true,
    document_changed: true,
    blocks: [{
      id: "b1",
      change: "modified",
      fields: [{ path: "label", before_exists: true, after_exists: true, before: "A", after: "B" }],
    }],
    nets: [],
    document_fields: [],
  },
  configuration: [{
    path: "design_configuration.verification_package",
    before_exists: true,
    after_exists: true,
    before: "legacy",
    after: "fifo_basic",
  }],
  assets: [],
  generation: [],
  checksum: `sha256:${"d".repeat(64)}`,
};

const preview: IdeRestorePreview = {
  schema: 1,
  design_id: designId,
  revision_id: rev3,
  current: { source: sourceView, structure: structureView, source_etag: '"source-etag"', structure_etag: '"structure-etag"' },
  target_source: source,
  target_structure: null,
  requires_legacy_absent_confirmation: true,
};

function history(call: Call): Response {
  if (call.method !== "GET" || call.url.pathname !== revisionsPath) return unexpected(call);
  if (call.url.searchParams.get("cursor") === "cursor-2") {
    return json({ items: [summary(1, rev1)], next_cursor: null, has_more: false, count: 3 });
  }
  return json({ items: [summary(3, rev3), summary(2, rev2)], next_cursor: "cursor-2", has_more: true, count: 3 });
}

function mount(handler: (call: Call) => Response, canManage = true) {
  const calls: Call[] = [];
  const fetchImpl = vi.fn<typeof fetch>(async (input, init = {}) => {
    const url = new URL(String(input), "http://localhost");
    const call: Call = { method: init.method ?? "GET", url, headers: new Headers(init.headers), body: init.body };
    calls.push(call);
    const revisionId = url.pathname.startsWith(`${revisionsPath}/`) ? url.pathname.slice(revisionsPath.length + 1) : "";
    if (call.method === "GET" && [rev1, rev2, rev3, rev4].includes(revisionId)) {
      return json(revisionView(Number(revisionId[0]), revisionId));
    }
    return handler(call);
  });
  const client = createEnterpriseClient({ fetchImpl });
  const ide = client.ide(scope);
  render(
    <I18nProvider initialLang="en">
      <MemoryRouter initialEntries={[`${root}/designs/${designId}/revisions`]}>
        <Routes>
          <Route path={`${root}/designs/:designId/revisions`}
            element={<DesignRevisionsPage ide={ide} root={root} canManage={canManage} designId={designId} />} />
        </Routes>
      </MemoryRouter>
    </I18nProvider>,
  );
  return { calls };
}

it("pages the signed revision cursor and inspects one fixed revision", async () => {
  const { calls } = mount((call) => {
    if (call.method === "GET" && call.url.pathname === `${revisionsPath}/${rev3}`) return json(revisionView(3, rev3));
    return history(call);
  });

  const tree = await screen.findByRole("region", { name: "Revision tree" });
  expect(within(tree).getByText("2 / 3")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Load earlier revisions" }));
  await within(tree).findByRole("button", { name: /revision 1$/ });
  expect(within(tree).getByText("3 / 3")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Load earlier revisions" })).toBeNull();

  const lists = calls.filter((call) => call.method === "GET" && call.url.pathname === revisionsPath);
  expect(lists.map((call) => call.url.searchParams.get("cursor"))).toEqual([null, "cursor-2"]);
  expect(lists[0]!.url.searchParams.get("limit")).toBe("20");
  for (const call of calls) {
    expect(call.headers.get("Accept")).toBe(IDE_MEDIA_TYPE);
  }

  fireEvent.click(screen.getByRole("button", { name: "Toggle revision 2 branch" }));
  expect(within(tree).queryByRole("button", { name: /revision 3$/ })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Toggle revision 2 branch" }));
  fireEvent.click(within(tree).getByRole("button", { name: /revision 3$/ }));
  expect(await screen.findByText(`sha256:${"7".repeat(64)}`)).toBeTruthy();
  expect(calls.some((call) => call.url.pathname === `${revisionsPath}/${rev3}`)).toBe(true);
});

it("compares two chosen revisions and renders file, structure and configuration deltas", async () => {
  const { calls } = mount((call) => {
    if (call.method === "GET" && call.url.pathname === `${revisionsPath}/${rev2}/diff/${rev3}`) return json(diff);
    return history(call);
  });

  await screen.findByRole("button", { name: "Compare" });
  fireEvent.click(screen.getByRole("button", { name: "Compare" }));
  fireEvent.change(screen.getByLabelText("Base"), { target: { value: rev2 } });
  fireEvent.change(screen.getByLabelText("Compare"), { target: { value: rev3 } });
  fireEvent.click(screen.getByRole("button", { name: "Compare revisions" }));

  expect(await screen.findByText("These two revisions differ.")).toBeTruthy();
  expect(screen.getByText("present → legacy_absent · semantic changed · document changed")).toBeTruthy();
  expect(screen.getByText('design_configuration.verification_package: "legacy" → "fifo_basic"')).toBeTruthy();
  expect(screen.getByText(diff.checksum)).toBeTruthy();
  expect(calls.some((call) => call.url.pathname === `${revisionsPath}/${rev2}/diff/${rev3}`)).toBe(true);
});

it("opens a side-by-side comparison that reads both stored file versions", async () => {
  const filePath = `${designPath}/files/rtl/fifo_top.sv`;
  const fileView = (revisionId: string, text: string, marker: string) => ({
    schema: 1, design_id: designId, path: "rtl/fifo_top.sv", role: "source", text,
    checksum: `sha256:${marker.repeat(64)}`, size_bytes: text.length, source_version: null,
    source_checksum: null, revision_id: revisionId,
  });
  const { calls } = mount((call) => {
    const revisionId = call.url.searchParams.get("revision_id");
    if (call.method === "GET" && call.url.pathname === `${revisionsPath}/${rev2}/diff/${rev3}`) return json(diff);
    if (call.method === "GET" && call.url.pathname === filePath && revisionId === rev2) {
      return json(fileView(rev2, "a\n", "1"));
    }
    if (call.method === "GET" && call.url.pathname === filePath && revisionId === rev3) {
      return json(fileView(rev3, "b\n", "2"));
    }
    return history(call);
  });

  await screen.findByRole("button", { name: "Compare" });
  fireEvent.click(screen.getByRole("button", { name: "Compare" }));
  fireEvent.change(screen.getByLabelText("Base"), { target: { value: rev2 } });
  fireEvent.change(screen.getByLabelText("Compare"), { target: { value: rev3 } });
  fireEvent.click(screen.getByRole("button", { name: "Compare revisions" }));
  await screen.findByText("These two revisions differ.");
  // 服务端 hunks 仍然直接可见，并排视图是额外能力而不是唯一入口。
  expect(screen.getByText("@@ -1 +1 @@")).toBeTruthy();

  fireEvent.click(screen.getByRole("button", { name: "Compare side by side" }));
  expect(await screen.findByText("Base · Revision 2")).toBeTruthy();
  const reads = calls.filter((call) => call.url.pathname === filePath);
  expect(reads.map((call) => call.url.searchParams.get("revision_id"))).toEqual([rev2, rev3]);
  expect(screen.getByText(/Checksums sha256:1{64} → sha256:2{64}/)).toBeTruthy();
  expect(calls.every((call) => call.method === "GET")).toBe(true);
});

it("restores the drafts with the preview ETag and the preconditions the preview returned", async () => {
  const { calls } = mount((call) => {
    if (call.method === "POST" && call.url.pathname === `${revisionsPath}/${rev3}/restore-preview`) {
      return json(preview, 200, { ETag: '"restore-etag"' });
    }
    if (call.method === "POST" && call.url.pathname === `${revisionsPath}/${rev3}/restore`) {
      return json({ schema: 1, design_id: designId, restored_from: rev3, drafts: preview.current });
    }
    return history(call);
  });

  await screen.findByRole("button", { name: "Restore" });
  fireEvent.click(screen.getByRole("button", { name: "Restore" }));
  const region = within(screen.getByRole("heading", { name: "Restore to drafts" }).parentElement!);
  fireEvent.click(region.getByRole("button", { name: "Preview restore" }));

  expect(await screen.findByText(rev3, { selector: "code" })).toBeTruthy();
  const previewCall = calls.find((call) => call.url.pathname.endsWith("/restore-preview"))!;
  // 预检不带请求体：它是写操作，但不能被降级成 GET。
  expect(previewCall.method).toBe("POST");
  expect(previewCall.body).toBeUndefined();
  expect(previewCall.headers.get("Content-Type")).toBeNull();

  fireEvent.click(screen.getByLabelText("Replace the current source and structure drafts"));
  fireEvent.click(screen.getByLabelText(/no fixed structure/));
  fireEvent.click(screen.getByRole("button", { name: "Restore the drafts" }));

  expect(await screen.findByText(`Restored the drafts from revision ${rev3}. Commit to create a new revision.`)).toBeTruthy();
  const restoreCall = calls.find((call) => call.url.pathname.endsWith("/restore"))!;
  expect(restoreCall.headers.get("If-Match")).toBe('"restore-etag"');
  expect(restoreCall.headers.get("Idempotency-Key")).toBeTruthy();
  expect(JSON.parse(String(restoreCall.body))).toEqual({
    schema: 1,
    source: { version: 3, checksum: sourceView.checksum },
    structure: { version: 2, checksum: structureView.checksum },
    confirmation: true,
    accept_legacy_absent: true,
  });
});

it("keeps restore disabled until the legacy-absent confirmation is accepted too", async () => {
  const { calls } = mount((call) => {
    if (call.method === "POST" && call.url.pathname === `${revisionsPath}/${rev3}/restore-preview`) {
      return json(preview, 200, { ETag: '"restore-etag"' });
    }
    return history(call);
  });

  await screen.findByRole("button", { name: "Restore" });
  fireEvent.click(screen.getByRole("button", { name: "Restore" }));
  const region = within(screen.getByRole("heading", { name: "Restore to drafts" }).parentElement!);
  fireEvent.click(region.getByRole("button", { name: "Preview restore" }));
  await screen.findByText(/no fixed structure/);

  const restore = screen.getByRole("button", { name: "Restore the drafts" }) as HTMLButtonElement;
  expect(restore.disabled).toBe(true);
  fireEvent.click(screen.getByLabelText("Replace the current source and structure drafts"));
  expect(restore.disabled).toBe(true);
  fireEvent.click(screen.getByLabelText(/no fixed structure/));
  expect(restore.disabled).toBe(false);
  expect(calls.some((call) => call.url.pathname.endsWith("/restore"))).toBe(false);
});

it("commits the drafts with the preconditions it just read", async () => {
  const { calls } = mount((call) => {
    if (call.method === "GET" && call.url.pathname === `${designPath}/draft`) return json(sourceView);
    if (call.method === "GET" && call.url.pathname === `${designPath}/structure/draft`) return json(structureView);
    if (call.method === "POST" && call.url.pathname === revisionsPath) {
      return json({ schema: 1, created: true, revision: revisionView(4, rev4) }, 201);
    }
    return history(call);
  });

  await screen.findByRole("button", { name: "Commit draft" });
  fireEvent.click(screen.getByRole("button", { name: "Commit draft" }));
  fireEvent.change(screen.getByLabelText("Message"), { target: { value: "release 1" } });
  fireEvent.click(screen.getByRole("button", { name: "Commit revision" }));

  expect(await screen.findByText("Committed revision 4.")).toBeTruthy();
  const commitCall = calls.find((call) => call.method === "POST")!;
  expect(commitCall.url.pathname).toBe(revisionsPath);
  expect(commitCall.headers.get("Idempotency-Key")).toBeTruthy();
  expect(JSON.parse(String(commitCall.body))).toEqual({
    schema: 1,
    source: { version: 3, checksum: sourceView.checksum },
    structure: { version: 2, checksum: structureView.checksum },
    message: "release 1",
  });
});

it("refuses to page unsigned when the server has no cursor signing key", async () => {
  mount(() => json({ code: "CONFIGURATION_ERROR", message: "cursor signing key is not configured" }, 500));

  expect(await screen.findByText(/CDA_IDE_CURSOR_KEY/)).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Load earlier revisions" })).toBeNull();
});

it("keeps every write entry disabled for a read-only role", async () => {
  const { calls } = mount(history, false);

  await screen.findByRole("region", { name: "Revision tree" });
  expect(screen.queryByRole("button", { name: "Restore" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Commit draft" })).toBeNull();
  await waitFor(() => expect(calls.some((call) => call.method !== "GET")).toBe(false));
});
