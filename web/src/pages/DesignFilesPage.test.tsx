/**
 * DesignFilesPage：文件级 ETag 写入、整草稿回写、入口/编译顺序与 Revision 只读浏览。
 *
 * 断言只落在真实请求上：已有文件用文件级 ETag，新建文件与整草稿回写用整草稿 ETag；
 * 入口文件不能直接删除；Revision 模式下写入口全部不可用。
 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { expect, it, vi } from "vitest";

import { createEnterpriseClient } from "../api/enterprise";
import { I18nProvider } from "../i18n/I18nContext";
import {
  IDE_MEDIA_TYPE,
  type IdeRevisionSummary,
  type IdeRevisionView,
  type IdeSourceDraft,
  type IdeSourceDraftView,
  type IdeSourceFile,
  type IdeSourceFileView,
} from "../api/ideDesigns";
import { DesignFilesPage } from "./DesignFilesPage";

const scope = { tenant: "tenant", project: "project", workspace: "main" };
const api = `/api/v3/workspaces/${scope.tenant}/${scope.project}/${scope.workspace}`;
const root = "/workspaces/tenant/project/main";
const designId = "d".repeat(32);
const rev1 = "1".repeat(32);
const designPath = `${api}/designs/${designId}`;
const entryPath = "rtl/fifo_top.sv";
const corePath = "rtl/fifo_core.sv";
const headerPath = "rtl/defs.svh";
const draftChecksum = `sha256:${"a".repeat(64)}`;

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

function digestFor(path: string): string {
  const seed = Array.from(path).reduce((total, char) => (total * 31 + char.codePointAt(0)!) % 0xffff, 7);
  return `sha256:${seed.toString(16).padStart(64, "0")}`;
}

function sourceFile(path: string, role: "source" | "header", text: string): IdeSourceFile {
  const digest = digestFor(path);
  return { path, role, size_bytes: text.length, file_digest: digest, artifact: { uri: "memory://source", checksum: digest } };
}

const summary: IdeRevisionSummary = {
  schema: 1,
  design_id: designId,
  revision_id: rev1,
  seq: 1,
  snapshot_hash: `sha256:${"b".repeat(64)}`,
  parent_revision_id: null,
  restored_from: null,
  message: "first",
  created_by: "user:fixture",
  created_at: "2026-01-01T00:00:00Z",
  top_module: "fifo_top",
  entry_file: entryPath,
  verification_package: "fifo_basic",
  file_count: 3,
  total_bytes: 64,
  manifest_identity_required: true,
};

/** Revision 视图固定为提交时的清单：草稿后续改动不能改变它。 */
const revisionTexts = new Map<string, { role: "source" | "header"; text: string }>([
  [entryPath, { role: "source", text: "module fifo_top;\nendmodule\n" }],
  [corePath, { role: "source", text: "module fifo_core;\nendmodule\n" }],
  [headerPath, { role: "header", text: "// defs\n" }],
]);

const revisionSource: IdeSourceDraft = {
  schema: 4,
  design_id: designId,
  base_revision_id: null,
  top_module: "fifo_top",
  entry_file: entryPath,
  files: Array.from(revisionTexts, ([path, item]) => sourceFile(path, item.role, item.text)),
  compile_order: [entryPath, corePath],
  include_dirs: ["."],
  parameters: { DEPTH: 16 },
  declared_ports: null,
  constraints: [],
  design_configuration: { verification_package: "fifo_basic" },
  generation: [],
  assets: [],
  legacy_toolchain: null,
};

const revisionView: IdeRevisionView = {
  schema: 1,
  design_id: designId,
  revision_id: rev1,
  seq: 1,
  identity_schema: 2,
  snapshot_hash: summary.snapshot_hash,
  parent_revision_id: null,
  message: "first",
  created_by: "user:fixture",
  created_at: "2026-01-01T00:00:00Z",
  source: revisionSource,
  structure: null,
};

/** 每次调用都从当前状态派生响应：写入推进版本，读取反映已保存正文。 */
function server() {
  const state = {
    version: 2,
    entry: entryPath,
    order: [entryPath, corePath],
    files: new Map(revisionTexts),
  };
  const draft = (): IdeSourceDraft => ({
    ...revisionSource,
    entry_file: state.entry,
    compile_order: [...state.order],
    files: Array.from(state.files, ([path, item]) => sourceFile(path, item.role, item.text)),
  });
  const draftView = (): IdeSourceDraftView => ({
    schema: 1,
    design_id: designId,
    source_version: state.version,
    checksum: draftChecksum,
    updated_by: "user:fixture",
    updated_at: "2026-01-02T00:00:00Z",
    draft: draft(),
    divergent_files: [],
  });
  const fileView = (path: string, revision: boolean): IdeSourceFileView => {
    const item = revision ? revisionTexts.get(path) : state.files.get(path);
    if (!item) throw new Error(`Unknown file ${path}`);
    return {
      schema: 1,
      design_id: designId,
      path,
      role: item.role,
      text: item.text,
      checksum: digestFor(path),
      size_bytes: item.text.length,
      source_version: revision ? null : state.version,
      source_checksum: revision ? null : draftChecksum,
      revision_id: revision ? rev1 : null,
    };
  };
  return (call: Call): Response => {
    const path = call.url.pathname;
    const revision = call.url.searchParams.get("revision_id") !== null;
    const filePrefix = `${designPath}/files/`;
    if (call.method === "GET" && path === `${designPath}/draft`) return json(draftView(), 200, { ETag: '"draft-etag"' });
    if (call.method === "GET" && path === `${designPath}/revisions`) {
      return json({ items: [summary], next_cursor: null, has_more: false, count: 1 });
    }
    if (call.method === "GET" && path === `${designPath}/revisions/${rev1}`) return json(revisionView);
    if (call.method === "GET" && path.startsWith(filePrefix)) {
      return json(fileView(decodeURIComponent(path.slice(filePrefix.length)), revision),
        200, { ETag: revision ? '"revision-file-etag"' : '"file-etag"' });
    }
    if (call.method === "PUT" && path.startsWith(filePrefix)) {
      const logical = decodeURIComponent(path.slice(filePrefix.length));
      const body = JSON.parse(String(call.body)) as { text: string; role: "source" | "header" };
      state.files.set(logical, { role: body.role, text: body.text });
      if (body.role === "source" && !state.order.includes(logical)) state.order = [...state.order, logical];
      state.version += 1;
      return json(draftView(), 200, { ETag: '"draft-etag"' });
    }
    if (call.method === "PATCH" && path.startsWith(filePrefix)) {
      const logical = decodeURIComponent(path.slice(filePrefix.length));
      const target = (JSON.parse(String(call.body)) as { target: string }).target;
      const item = state.files.get(logical);
      if (!item) return unexpected(call);
      state.files.delete(logical);
      state.files.set(target, item);
      state.order = state.order.map((entry) => (entry === logical ? target : entry));
      if (state.entry === logical) state.entry = target;
      state.version += 1;
      return json(draftView(), 200, { ETag: '"draft-etag"' });
    }
    if (call.method === "DELETE" && path.startsWith(filePrefix)) {
      const logical = decodeURIComponent(path.slice(filePrefix.length));
      state.files.delete(logical);
      state.order = state.order.filter((entry) => entry !== logical);
      state.version += 1;
      return json(draftView(), 200, { ETag: '"draft-etag"' });
    }
    if (call.method === "PUT" && path === `${designPath}/draft`) {
      const body = JSON.parse(String(call.body)) as IdeSourceDraft;
      state.entry = body.entry_file ?? state.entry;
      state.order = [...body.compile_order];
      state.version += 1;
      return json(draftView(), 200, { ETag: '"draft-etag"' });
    }
    return unexpected(call);
  };
}

function mount(handler: (call: Call) => Response, canManage = true, query = "") {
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
      <MemoryRouter initialEntries={[`${root}/designs/${designId}/files${query}`]}>
        <Routes>
          <Route path={`${root}/designs/:designId/files`}
            element={<DesignFilesPage ide={ide} root={root} canManage={canManage} designId={designId} />} />
          {/* 丢弃确认要能观察到「真的走完了导航」，所以目标页必须存在。 */}
          <Route path={`${root}/designs/:designId/overview`} element={<p>Overview page body</p>} />
        </Routes>
      </MemoryRouter>
    </I18nProvider>,
  );
  return { calls };
}

async function openFile(name: string) {
  fireEvent.click(await screen.findByRole("button", { name }));
  return (await screen.findByLabelText("RTL source")) as HTMLTextAreaElement;
}

it("keeps the checksum-pinned source line when the linked revision file first loads", async () => {
  const path = "rtl/fifo_top.sv";
  const query = new URLSearchParams({ revision: rev1, file: path, line: "2", checksum: digestFor(path), rtlScope: "u_core" });
  mount(server(), true, `?${query}`);
  const reverse = await screen.findByRole("link", { name: "Locate in RTL" });
  expect((screen.getByLabelText("RTL source line") as HTMLInputElement).value).toBe("2");
  expect(reverse.getAttribute("href")).toContain(`source=${encodeURIComponent(path)}&line=2&rtlScope=u_core`);
});

it("saves an edited file with the ETag the file read returned", async () => {
  const { calls } = mount(server());
  const editor = await openFile("fifo_top.sv");
  expect(editor.value).toContain("module fifo_top;");
  for (const call of calls) {
    expect(call.headers.get("Accept")).toBe(IDE_MEDIA_TYPE);
  }

  fireEvent.change(editor, { target: { value: "module fifo_top;\n// edited\nendmodule\n" } });
  fireEvent.click(screen.getByRole("button", { name: "Save" }));

  expect(await screen.findByText("Saved rtl/fifo_top.sv. The source draft is now v3.")).toBeTruthy();
  const put = calls.find((call) => call.method === "PUT")!;
  expect(put.url.pathname).toBe(`${designPath}/files/rtl/fifo_top.sv`);
  expect(put.headers.get("If-Match")).toBe('"file-etag"');
  expect(JSON.parse(String(put.body))).toEqual({
    schema: 1,
    text: "module fifo_top;\n// edited\nendmodule\n",
    role: "source",
  });
});

it("creates a new file with the whole-draft ETag because the file has none yet", async () => {
  const { calls } = mount(server());
  await screen.findByRole("button", { name: "fifo_top.sv" });

  fireEvent.click(screen.getByText("New file"));
  fireEvent.change(screen.getByLabelText("Path"), { target: { value: "rtl/extra.sv" } });
  fireEvent.click(screen.getByRole("button", { name: "Create file" }));

  expect(await screen.findByText("Created rtl/extra.sv. The source draft is now v3.")).toBeTruthy();
  const put = calls.find((call) => call.method === "PUT")!;
  expect(put.url.pathname).toBe(`${designPath}/files/rtl/extra.sv`);
  expect(put.headers.get("If-Match")).toBe('"draft-etag"');
  expect(JSON.parse(String(put.body))).toEqual({ schema: 1, text: "// rtl/extra.sv\n", role: "source" });
  // 新建后文件树与正文都必须来自服务端，而不是本地猜测。
  expect(await screen.findByRole("button", { name: "extra.sv" })).toBeTruthy();
});

it("renames and deletes with the file ETag, and refuses to delete the entry file", async () => {
  const { calls } = mount(server());
  await openFile("fifo_top.sv");

  fireEvent.click(screen.getByText("Delete file", { selector: "summary" }));
  expect((screen.getByLabelText("Confirm deletion") as HTMLInputElement).disabled).toBe(true);
  expect((screen.getByRole("button", { name: "Delete file" }) as HTMLButtonElement).disabled).toBe(true);
  expect(screen.getByText("Change the entry file first.")).toBeTruthy();

  fireEvent.click(screen.getByText("Rename file", { selector: "summary" }));
  fireEvent.change(screen.getByLabelText("New path"), { target: { value: "rtl/fifo_main.sv" } });
  fireEvent.click(screen.getByRole("button", { name: "Rename file" }));
  expect(await screen.findByText(/^Renamed rtl\/fifo_top\.sv to rtl\/fifo_main\.sv\./)).toBeTruthy();
  const patch = calls.find((call) => call.method === "PATCH")!;
  expect(patch.url.pathname).toBe(`${designPath}/files/rtl/fifo_top.sv`);
  expect(patch.headers.get("If-Match")).toBe('"file-etag"');
  expect(JSON.parse(String(patch.body))).toEqual({ schema: 1, target: "rtl/fifo_main.sv" });

  await openFile("defs.svh");
  fireEvent.click(screen.getByLabelText("Confirm deletion"));
  fireEvent.click(screen.getByRole("button", { name: "Delete file" }));
  expect(await screen.findByText(/^Deleted rtl\/defs\.svh\./)).toBeTruthy();
  const remove = calls.find((call) => call.method === "DELETE")!;
  expect(remove.url.pathname).toBe(`${designPath}/files/rtl/defs.svh`);
  expect(remove.headers.get("If-Match")).toBe('"file-etag"');
});

it("changes the compile order and the entry file through the whole draft", async () => {
  const { calls } = mount(server());
  await screen.findByRole("button", { name: "fifo_top.sv" });

  fireEvent.click(screen.getByRole("button", { name: `Move ${entryPath} down` }));
  expect(await screen.findByText(/^Compile order updated\./)).toBeTruthy();
  const moved = calls.find((call) => call.method === "PUT" && call.url.pathname === `${designPath}/draft`)!;
  expect(moved.headers.get("If-Match")).toBe('"draft-etag"');
  const movedBody = JSON.parse(String(moved.body)) as IdeSourceDraft;
  expect(movedBody.compile_order).toEqual([corePath, entryPath]);
  // 整草稿回写必须保留服务端给出的清单与 artifact，只改允许的字段。
  expect(movedBody.files.map((item) => item.path)).toEqual([entryPath, corePath, headerPath]);
  expect(movedBody.files[0]!.artifact).toEqual(revisionSource.files[0]!.artifact);

  fireEvent.click(screen.getByRole("button", { name: `Set ${corePath} as entry` }));
  expect(await screen.findByText(/^The entry file is now rtl\/fifo_core\.sv\./)).toBeTruthy();
  const entry = calls.filter((call) => call.method === "PUT" && call.url.pathname === `${designPath}/draft`).pop()!;
  expect((JSON.parse(String(entry.body)) as IdeSourceDraft).entry_file).toBe(corePath);
});

it("browses a revision read-only and disables every write entry", async () => {
  const { calls } = mount(server());
  await screen.findByRole("button", { name: "fifo_top.sv" });

  await screen.findByRole("option", { name: /^Revision / });
  fireEvent.change(screen.getByLabelText("Source version"), { target: { value: rev1 } });
  expect(await screen.findByText("Read only")).toBeTruthy();
  const editor = await openFile("fifo_top.sv");
  expect(editor.disabled).toBe(true);
  expect((screen.getByRole("button", { name: "Save" }) as HTMLButtonElement).disabled).toBe(true);
  expect(screen.queryByRole("button", { name: "Create file" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Rename file" })).toBeNull();
  expect(screen.getByRole("button", { name: "Export ZIP" })).toBeTruthy();
  const revisionRead = calls.find((call) => call.url.searchParams.get("revision_id") === rev1)!;
  expect(revisionRead.url.pathname).toBe(`${designPath}/files/rtl/fifo_top.sv`);
  await waitFor(() => expect(calls.some((call) => call.method !== "GET")).toBe(false));
});

it("keeps every write entry disabled for a read-only role", async () => {
  const { calls } = mount(server(), false);
  const editor = await openFile("fifo_top.sv");

  expect(screen.getByText("Read only")).toBeTruthy();
  expect(editor.disabled).toBe(true);
  expect((screen.getByRole("button", { name: "Save" }) as HTMLButtonElement).disabled).toBe(true);
  expect(screen.queryByText("New file", { selector: "summary" })).toBeNull();
  expect(screen.getAllByRole("button", { name: /^Set .* as entry$/ })
    .every((button) => (button as HTMLButtonElement).disabled)).toBe(true);
  await waitFor(() => expect(calls.some((call) => call.method !== "GET")).toBe(false));
});

it("asks before an in-app navigation can discard unsaved file text", async () => {
  const { calls } = mount(server());
  const editor = await openFile("fifo_top.sv");
  fireEvent.change(editor, { target: { value: "module fifo_top;\n// edited\nendmodule\n" } });

  fireEvent.click(screen.getByRole("link", { name: "Overview" }));
  expect(screen.getByRole("alertdialog")).toBeTruthy();
  expect(screen.getByText(/discards the unsaved text in this file/)).toBeTruthy();
  // 停在原地：正文仍在，而且一个写请求都没发。
  expect((screen.getByLabelText("RTL source") as HTMLTextAreaElement).value).toContain("// edited");
  fireEvent.click(screen.getByRole("button", { name: "Keep editing" }));
  expect(screen.queryByRole("alertdialog")).toBeNull();
  // 导航标题叫「Files」的节点有好几个，只有页头的 h1 能证明仍停在本页。
  expect(screen.getByRole("heading", { level: 1, name: "Files" })).toBeTruthy();

  fireEvent.click(screen.getByRole("link", { name: "Overview" }));
  fireEvent.click(screen.getByRole("button", { name: "Discard and continue" }));
  expect(await screen.findByText("Overview page body")).toBeTruthy();
  expect(calls.every((call) => call.method === "GET")).toBe(true);
});

it("defers switching to another file until the discard is confirmed", async () => {
  const { calls } = mount(server());
  const editor = await openFile("fifo_top.sv");
  fireEvent.change(editor, { target: { value: "module fifo_top;\n// edited\nendmodule\n" } });
  const readsBefore = calls.filter((call) => call.url.pathname.includes("/files/")).length;

  fireEvent.click(screen.getByRole("button", { name: "fifo_core.sv" }));
  expect(screen.getByRole("alertdialog")).toBeTruthy();
  expect((screen.getByLabelText("RTL source") as HTMLTextAreaElement).value).toContain("// edited");
  expect(calls.filter((call) => call.url.pathname.includes("/files/")).length).toBe(readsBefore);

  fireEvent.click(screen.getByRole("button", { name: "Discard and continue" }));
  await waitFor(() => expect((screen.getByLabelText("RTL source") as HTMLTextAreaElement).value)
    .toContain("module fifo_core;"));
  expect(calls.filter((call) => call.url.pathname.includes("/files/")).length).toBe(readsBefore + 1);
});
