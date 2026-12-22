/** DesignOverviewPage：只展示服务端真实支持的能力，且所有写入都带前置条件。 */
import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { expect, it, vi } from "vitest";

import { createEnterpriseClient } from "../api/enterprise";
import { I18nProvider } from "../i18n/I18nContext";
import {
  IDE_MEDIA_TYPE,
  type IdeDesignView,
  type IdeRevisionView,
  type IdeSourceDraftView,
  type IdeStructureDraftView,
} from "../api/ideDesigns";
import { DesignOverviewPage } from "./DesignOverviewPage";

const scope = { tenant: "tenant", project: "project", workspace: "main" };
const root = "/workspaces/tenant/project/main";
const designId = "d".repeat(32);
const revisionId = "b".repeat(32);
const path = `/api/v3/workspaces/${scope.tenant}/${scope.project}/${scope.workspace}/designs/${designId}`;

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

const design: IdeDesignView = {
  schema: 1,
  design_id: designId,
  design_key: "fifo",
  display_name: "FIFO",
  top_module: "fifo_top",
  status: "active",
  metadata: { description: "Synchronous FIFO.", category: "datapath", tags: ["fifo", "rtl"], template_source: null },
  metadata_version: 4,
  draft_authority: "assets",
  head_revision_id: revisionId,
  head_seq: 2,
  created_by: "user:fixture",
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-02T00:00:00Z",
};

const sourceDraft: IdeSourceDraftView = {
  schema: 1,
  design_id: designId,
  source_version: 3,
  checksum: `sha256:${"a".repeat(64)}`,
  updated_by: "user:fixture",
  updated_at: "2026-01-02T00:00:00Z",
  draft: {
    schema: 4,
    design_id: designId,
    base_revision_id: revisionId,
    top_module: "fifo_top",
    entry_file: "rtl/fifo_top.sv",
    files: [{
      path: "rtl/fifo_top.sv",
      role: "source",
      size_bytes: 128,
      file_digest: `sha256:${"c".repeat(64)}`,
      artifact: null,
    }],
    compile_order: ["rtl/fifo_top.sv"],
    include_dirs: [],
    parameters: { DEPTH: 16 },
    declared_ports: [
      { name: "clk", direction: "input", width: 1 },
      { name: "dout", direction: "output", width: 8 },
    ],
    constraints: [{ name: "no_overflow", kind: "sva", digest: `sha256:${"d".repeat(64)}` }],
    design_configuration: { verification_package: "fifo_basic" },
    generation: [],
    assets: [],
    legacy_toolchain: null,
  },
  divergent_files: [],
};

const structureDraft: IdeStructureDraftView = {
  schema: 1,
  design_id: designId,
  structure_version: 2,
  checksum: `sha256:${"e".repeat(64)}`,
  semantic_checksum: `sha256:${"f".repeat(64)}`,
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

const revisionView: IdeRevisionView = {
  schema: 1,
  design_id: designId,
  revision_id: revisionId,
  seq: 2,
  identity_schema: 2,
  snapshot_hash: `sha256:${"b".repeat(64)}`,
  parent_revision_id: null,
  message: "second cut",
  created_by: "user:fixture",
  created_at: "2026-01-01T00:00:00Z",
  source: sourceDraft.draft,
  structure: null,
};

/** 只读端点：设计、双草稿与 head Revision。 */
function reads(call: Call): Response | null {
  if (call.method !== "GET") return null;
  if (call.url.pathname === path) return json(design, 200, { ETag: '"design-etag"' });
  if (call.url.pathname === `${path}/draft`) return json(sourceDraft, 200, { ETag: '"source-etag"' });
  if (call.url.pathname === `${path}/structure/draft`) return json(structureDraft);
  if (call.url.pathname === `${path}/revisions/${revisionId}`) return json(revisionView);
  return null;
}

function mount(handler: (call: Call) => Response, canManage = true) {
  const calls: Call[] = [];
  const fetchImpl = vi.fn<typeof fetch>(async (input, init = {}) => {
    const url = new URL(String(input), "http://localhost");
    const call: Call = { method: init.method ?? "GET", url, headers: new Headers(init.headers), body: init.body };
    calls.push(call);
    return handler(call);
  });
  const client = createEnterpriseClient({ fetchImpl });
  const ide = client.ide(scope);
  render(
    <I18nProvider initialLang="en">
      <MemoryRouter>
        <DesignOverviewPage ide={ide} root={root} canManage={canManage} designId={designId} />
      </MemoryRouter>
    </I18nProvider>,
  );
  return { calls };
}

it("shows the design, its head revision and the source draft files", async () => {
  const { calls } = mount((call) => reads(call) ?? unexpected(call));

  expect(await screen.findByRole("heading", { name: "FIFO" })).toBeTruthy();
  expect(screen.getByRole("cell", { name: "rtl/fifo_top.sv" })).toBeTruthy();
  // head Revision 单独一次读取：必须等它回来，不能只看设计本身渲染完。
  expect(await screen.findByText(revisionId)).toBeTruthy();
  expect(screen.getByText("fifo_basic")).toBeTruthy();
  expect(screen.getByText("no_overflow")).toBeTruthy();
  // 历史在 Revisions 页：这里只读 head，且必须给出真实可达的入口，而不是声称没有列表端点。
  const historyLink = screen.getByRole("link", { name: "History →" });
  expect(historyLink.getAttribute("href")).toBe(`${root}/designs/${designId}/revisions`);
  // assets 权威的设计只给结构画布入口，legacy 工作台入口不得对它假装可用。
  const canvasLink = screen.getByRole("link", { name: "Open the structure canvas" });
  expect(canvasLink.getAttribute("href")).toBe(`${root}/designs/${designId}/canvas`);
  expect(screen.queryByRole("link", { name: "Open the Canvas editor" })).toBeNull();
  for (const call of calls) {
    expect(call.headers.get("Accept")).toBe(IDE_MEDIA_TYPE);
  }
});

it("renders older design projections that do not contain metadata", async () => {
  const legacy = { ...design, metadata: undefined };
  mount((call) => {
    if (call.method === "GET" && call.url.pathname === path) {
      return json(legacy, 200, { ETag: '"design-etag"' });
    }
    return reads(call) ?? unexpected(call);
  });

  expect(await screen.findByRole("heading", { name: "FIFO" })).toBeTruthy();
  expect(screen.getByText("Category").nextElementSibling?.textContent).toBe("—");
  expect(screen.getByText("Tags").nextElementSibling?.textContent).toBe("—");
  expect(screen.getByText("Template").nextElementSibling?.textContent).toBe("—");
});

it("keeps the overview usable when the source manifest lacks compile order", async () => {
  const { calls } = mount((call) => {
    if (call.method === "GET" && call.url.pathname === `${path}/draft`) {
      const { compile_order: _order, ...incomplete } = sourceDraft.draft;
      return json({ ...sourceDraft, draft: incomplete });
    }
    return reads(call) ?? unexpected(call);
  });
  expect(await screen.findByRole("heading", { name: "FIFO" })).toBeTruthy();
  expect(await screen.findByText(/source manifest is incomplete: compile_order/)).toBeTruthy();
  expect((screen.getByRole("button", { name: "Commit the current drafts as a revision" }) as HTMLButtonElement).disabled).toBe(true);
  expect(calls.every((call) => call.method === "GET")).toBe(true);
});

it("does not interpret an unsupported source schema as an empty draft", async () => {
  mount((call) => call.method === "GET" && call.url.pathname === `${path}/draft`
    ? json({ ...sourceDraft, draft: { schema: 3 } })
    : reads(call) ?? unexpected(call));
  expect(await screen.findByText("This source draft uses an unsupported manifest version.")).toBeTruthy();
  expect(screen.getByRole("heading", { name: "FIFO" })).toBeTruthy();
});

it("shows a legacy source and revision read-only without crashing", async () => {
  mount((call) => {
    if (call.url.pathname === path) return json({
      design_id: designId, design_key: "aster", display_name: "Aster RV32IM",
      top_module: "aster", status: "active", head_revision_id: revisionId,
      head_seq: 1, created_by: "user:test", created_at: design.created_at, updated_at: design.updated_at,
    });
    if (call.url.pathname === `${path}/draft`) return json({ version: 2, checksum: "legacy",
      draft: { schema: 3, top_module: "fifo", entry_file: "rtl/fifo.sv", files: [{ path: "rtl/fifo.sv", role: "source", text: "module fifo; endmodule" }],
        parameters: {}, design_configuration: { verification_package: "legacy" } } });
    if (call.url.pathname === `${path}/revisions/${revisionId}`) return json({
      revision: { design_revision_id: revisionId, seq: 1, snapshot_hash: "legacy-hash",
        parent_revision_id: null, message: "", created_by: "user:test", created_at: design.created_at, file_count: 1 },
      files: [],
    });
    if (call.url.pathname === `${path}/structure/draft`) return json({ code: "HTTP_ERROR" }, 404);
    return unexpected(call);
  });
  expect(await screen.findByRole("heading", { name: "Aster RV32IM" })).toBeTruthy();
  expect(await screen.findByText("Legacy design · read only")).toBeTruthy();
  expect(await screen.findByRole("cell", { name: "rtl/fifo.sv" })).toBeTruthy();
  expect(screen.getByText(/Draft top module/)).toBeTruthy();
  expect(await screen.findByText("legacy-hash")).toBeTruthy();
  expect((screen.getByRole("button", { name: "Commit the current drafts as a revision" }) as HTMLButtonElement).disabled).toBe(true);
  expect((screen.getByRole("button", { name: "Archive this design" }) as HTMLButtonElement).disabled).toBe(true);
});

it("commits both draft preconditions under one idempotency key", async () => {
  const { calls } = mount((call) => {
    if (call.method === "POST" && call.url.pathname === `${path}/revisions`) {
      return json({ schema: 1, created: true, revision: { ...revisionView, seq: 3 } }, 201);
    }
    return reads(call) ?? unexpected(call);
  });

  await screen.findByRole("heading", { name: "FIFO" });
  fireEvent.change(screen.getByLabelText("Revision message"), { target: { value: "third cut" } });
  fireEvent.click(screen.getByRole("button", { name: "Commit the current drafts as a revision" }));

  expect(await screen.findByText("Committed revision 3.")).toBeTruthy();
  const post = calls.find((call) => call.method === "POST")!;
  expect(post.headers.get("Idempotency-Key")).toBeTruthy();
  expect(JSON.parse(String(post.body))).toEqual({
    schema: 1,
    source: { version: 3, checksum: sourceDraft.checksum },
    structure: { version: 2, checksum: structureDraft.checksum },
    message: "third cut",
  });
});

it("exports exactly the head revision the server reported", async () => {
  const { calls } = mount((call) => {
    if (call.method === "GET" && call.url.pathname === `${path}/exports`) {
      return new Response("zip-bytes", {
        status: 200,
        headers: {
          "Content-Type": "application/zip",
          "Content-Disposition": 'attachment; filename="fifo-rev2.zip"',
        },
      });
    }
    return reads(call) ?? unexpected(call);
  });

  await screen.findByRole("heading", { name: "FIFO" });
  fireEvent.click(screen.getByRole("button", { name: "Export ZIP" }));

  expect(await screen.findByText("Exported fifo-rev2.zip.")).toBeTruthy();
  const exported = calls.find((call) => call.url.pathname === `${path}/exports`)!;
  expect(exported.url.searchParams.get("revision_id")).toBe(revisionId);
});

it("archives the design with the ETag it just read", async () => {
  const { calls } = mount((call) => {
    if (call.method === "PATCH" && call.url.pathname === path) {
      return json({ ...design, status: "archived" }, 200, { ETag: '"design-etag-2"' });
    }
    return reads(call) ?? unexpected(call);
  });

  await screen.findByRole("heading", { name: "FIFO" });
  fireEvent.click(screen.getByRole("button", { name: "Archive this design" }));

  expect(await screen.findByText("Design archived.")).toBeTruthy();
  const patch = calls.find((call) => call.method === "PATCH")!;
  expect(patch.headers.get("If-Match")).toBe('"design-etag"');
  expect(JSON.parse(String(patch.body))).toEqual({ schema: 1, status: "archived" });
});

it("asks for a reload instead of retrying blindly when the design changed underneath", async () => {
  const { calls } = mount((call) => {
    if (call.method === "PATCH" && call.url.pathname === path) {
      return json({ code: "PRECONDITION_FAILED", message: "stale design" }, 412);
    }
    return reads(call) ?? unexpected(call);
  });

  await screen.findByRole("heading", { name: "FIFO" });
  fireEvent.click(screen.getByRole("button", { name: "Archive this design" }));

  expect(await screen.findByText(/Design or drafts changed/)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Reload" })).toBeTruthy();
  expect(calls.filter((call) => call.method === "PATCH")).toHaveLength(1);
});

it("offers the same structure canvas path for a legacy draft authority", async () => {
  mount((call) => {
    if (call.method === "GET" && call.url.pathname === path) {
      return json({ ...design, draft_authority: "legacy" }, 200, { ETag: '"design-etag"' });
    }
    return reads(call) ?? unexpected(call);
  });

  const link = await screen.findByRole("link", { name: "Open the structure canvas" });
  expect(link.getAttribute("href")).toBe(`${root}/designs/${designId}/canvas`);
  expect(screen.queryByRole("link", { name: "Open the Canvas editor" })).toBeNull();
});

it("keeps every write disabled for a read-only role", async () => {
  const { calls } = mount((call) => reads(call) ?? unexpected(call), false);

  await screen.findByRole("heading", { name: "FIFO" });
  expect(screen.getByText("Your role can read this design but cannot change it.")).toBeTruthy();
  expect((screen.getByRole("button", { name: "Commit the current drafts as a revision" }) as HTMLButtonElement).disabled).toBe(true);
  expect((screen.getByRole("button", { name: "Archive this design" }) as HTMLButtonElement).disabled).toBe(true);
  expect(screen.queryByRole("region", { name: "Import a ZIP archive" })).toBeNull();
  expect(calls.some((call) => call.method !== "GET")).toBe(false);
});
