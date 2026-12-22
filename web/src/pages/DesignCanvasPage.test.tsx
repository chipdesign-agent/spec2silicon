/**
 * DesignCanvasPage：IDE v1 结构草稿的画布入口。
 *
 * 这里只验证页面必须守住的约定，转换器本身的覆盖在 lib/blockdiagram/structure.test.ts：
 * 1. 保存只能带刚读到的 ETag；ETag 陈旧时必须承认冲突而不是显示成功。
 * 2. 画布表达不了的构造必须整体只读，且不发出任何写请求。
 * 3. 读不回 rtl-structure@1 的草稿必须报错，不能退化成空画布诱导用户覆盖。
 * 4. Apply 前必须重新核对源码草稿版本；预览过期的前置条件不能拿来写。
 * 5. 工作区外壳（折叠/调宽/全屏）的状态只能来自真实 DOM 与浏览器 API；
 *    存不下、开不了都必须说出来，不能假装已记住或已进入全屏。
 */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, expect, it, vi } from "vitest";

import { createEnterpriseClient } from "../api/enterprise";
import { I18nProvider } from "../i18n/I18nContext";
import {
  IDE_MEDIA_TYPE,
  type IdeDesignView,
  type IdeGenerationApply,
  type IdeGenerationPreview,
  type IdeSourceDraft,
  type IdeSourceDraftView,
  type IdeStructureDraftView,
  type IdeStructureValidate,
} from "../api/ideDesigns";
import { readStructure, type StructureBlock, type StructureDocument, type StructureNet } from "../lib/blockdiagram/structure";
import { DRAFT_KEY_PREFIX, encodeDraft } from "../lib/blockdiagram/drafts";
import type { RtlIndex, RtlPort } from "../lib/rtlIndex";
import { DesignCanvasPage } from "./DesignCanvasPage";

const scope = { tenant: "tenant", project: "project", workspace: "main" };
const api = `/api/v3/workspaces/${scope.tenant}/${scope.project}/${scope.workspace}`;
const root = "/workspaces/tenant/project/main";
const designId = "d".repeat(32);
const designPath = `${api}/designs/${designId}`;
const draftPath = `${designPath}/draft`;
const structurePath = `${designPath}/structure/draft`;
const validatePath = `${designPath}/structure/validate`;
const generatePath = `${designPath}/generate`;
const applyPath = `${designPath}/generation-applications`;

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

function structureBlock(overrides: Partial<StructureBlock> & { id: string; name: string }): StructureBlock {
  return {
    parent_id: null,
    kind: "logic",
    x: 0,
    y: 0,
    width: 8,
    depth: null,
    io_direction: null,
    note: "",
    ports: [],
    collapsed: false,
    gate: null,
    configuration: {},
    external_source: null,
    ...overrides,
  };
}

const producer = structureBlock({ id: "b1", name: "producer", kind: "register", x: 40, y: 60,
  ports: [{ id: "p1", name: "q", direction: "output", width: 8 }], configuration: { drive: 12 } });
const consumer = structureBlock({ id: "b2", name: "consumer", x: 260, y: 60,
  ports: [{ id: "p1", name: "d", direction: "input", width: 8 }] });
const wire: StructureNet = { id: "n1", scope_id: null, from: { block: "b1", port: "p1" },
  to: { block: "b2", port: "p1" } };

const structureDocument: StructureDocument = {
  schema: "rtl-structure@1",
  design_id: designId,
  presence: "present",
  blocks: { b1: producer, b2: consumer },
  nets: { n1: wire },
  block_order: ["b1", "b2"],
  net_order: ["n1"],
  cursor: { block: 2, net: 1 },
};

const designView: IdeDesignView = {
  schema: 1,
  design_id: designId,
  design_key: "fifo_core",
  display_name: "FIFO core",
  top_module: "fifo_top",
  status: "active",
  metadata: { description: "", category: "", tags: [], template_source: null },
  metadata_version: 1,
  draft_authority: "assets",
  head_revision_id: null,
  head_seq: 0,
  created_by: "user:fixture",
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-02T00:00:00Z",
};

function structureView(draft: unknown, version = 2): IdeStructureDraftView {
  return {
    schema: 1,
    design_id: designId,
    structure_version: version,
    checksum: `sha256:${"c".repeat(64)}`,
    semantic_checksum: `sha256:${"d".repeat(64)}`,
    updated_by: "user:fixture",
    updated_at: "2026-01-02T00:00:00Z",
    // 部分用例就是要塞入坏 schema 的草稿来验证页面不会退化成空画布，
    // 所以入参只能放宽到 unknown，真实的严格解析由 lib/blockdiagram/structure 完成。
    draft: draft as StructureDocument,
  };
}

const sourceDraftBody: IdeSourceDraft = {
  schema: 4,
  design_id: designId,
  base_revision_id: null,
  top_module: "fifo_top",
  entry_file: "rtl/fifo_top.sv",
  files: [{
    path: "rtl/fifo_top.sv", role: "source", size_bytes: 24, file_digest: `sha256:${"1".repeat(64)}`,
    artifact: { uri: "memory://source" },
  }],
  compile_order: ["rtl/fifo_top.sv"],
  include_dirs: [],
  parameters: {},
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
  source_version: 5,
  checksum: `sha256:${"e".repeat(64)}`,
  updated_by: "user:fixture",
  updated_at: "2026-01-02T00:00:00Z",
  draft: sourceDraftBody,
  divergent_files: [],
};

const validationView: IdeStructureValidate = {
  schema: 1,
  design_id: designId,
  source: { version: 5, checksum: sourceView.checksum },
  structure: { version: 2, checksum: `sha256:${"c".repeat(64)}` },
  structure_semantic_checksum: `sha256:${"d".repeat(64)}`,
  ok: false,
  diagnostics: ["producer has no clock port; the generated module would be untestable."],
};

const previewView: IdeGenerationPreview = {
  schema: 1,
  design_id: designId,
  generation_id: "g".repeat(32),
  generator_version: "generator-3",
  source: { version: 5, checksum: sourceView.checksum },
  structure: { version: 2, checksum: `sha256:${"c".repeat(64)}` },
  structure_semantic_checksum: `sha256:${"d".repeat(64)}`,
  files: [{ path: "rtl/fifo_top.sv", role: "source", size_bytes: 32, checksum: `sha256:${"f".repeat(64)}`,
    text: "module fifo_top(\n  input logic clk\n);\nendmodule\n" }],
  entry_suggestion: "rtl/fifo_top.sv",
  checks: ["verilator lint clean"],
  warnings: ["no assertions generated for b1"],
  conflicts: ["rtl/fifo_top.sv already exists in the source draft"],
  provenance: "llm",
  model: "fixture-model",
  spec_source: "requirement",
  attempts: 1,
};

const applyView: IdeGenerationApply = {
  schema: 1,
  design_id: designId,
  generation_id: previewView.generation_id,
  applied: ["rtl/fifo_top.sv"],
  replaced: ["rtl/fifo_top.sv"],
  divergent: [],
  source_version: 6,
  source_checksum: `sha256:${"a".repeat(64)}`,
};

/** 默认只回答三个读请求；写请求由各个用例自己接管。 */
function reads(call: Call): Response | null {
  const { method, url } = call;
  if (method !== "GET") return null;
  if (url.pathname === designPath) return json(designView, 200, { ETag: '"design-etag"' });
  if (url.pathname === structurePath) return json(structureView(structureDocument), 200, { ETag: '"structure-etag-1"' });
  return null;
}

// 面板布局会写 localStorage；不清的话上一个用例的折叠态会泄到下一个用例。
beforeEach(() => { window.localStorage.clear(); });

function mount(handler: (call: Call) => Response, canManage = true, withAssistant = false, search = "") {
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
      <MemoryRouter initialEntries={[`${root}/designs/${designId}/canvas${search}`]}>
        <Routes>
          <Route path={`${root}/designs/:designId/canvas`}
            element={<DesignCanvasPage client={client} scope={scope} ide={ide} root={root}
              canvasDesignKey="fifo_core"
              api={withAssistant ? client.workspace(scope) : undefined}
              canManage={canManage} designId={designId} selectedRun={null} onRunSelected={() => undefined} />} />
          {/* 丢弃确认要能观察到「真的走完了导航」，目标页必须存在。 */}
          <Route path={`${root}/designs/:designId/files`} element={<p>Files page body</p>} />
        </Routes>
      </MemoryRouter>
    </I18nProvider>,
  );
  return { calls };
}

async function canvasReady(): Promise<void> {
  // 块名在连接列表里也会出现（producer.q → consumer.d），而按钮的可访问名是
  // “类型标签 + 名字”直接拼接，所以用行尾锁定块名。
  await screen.findByRole("button", { name: /producer$/ });
  await screen.findByRole("button", { name: /consumer$/ });
}

/** 结构生成面板在底部 Dock 的 AI Design / RTL 页签里，先展开再操作。 */
function openGenerationDock(): void {
  fireEvent.click(screen.getByRole("tab", { name: "AI Design / RTL" }));
}

const indexedRevision = "b".repeat(32);

function indexedCanvas(call: Call, emptyDraft: boolean, head = indexedRevision) {
  const revision = indexedRevision;
  const scopePort: RtlPort = { bits: [6, 7], direction: "input", offset: 0, upto: false, source: [] };
  const source = [{ path: "rtl/fifo_top.sv", start_line: 12, start_column: 1, end_line: 14, end_column: 1 }];
  const index: RtlIndex = {
    schema_version: 1, design_id: designId, revision_id: revision, recipe: "test", snapshot_hash: "test",
    top: "fifo_top", compiler: "test", native_checksum: "test", file_checksums: { "rtl/fifo_top.sv": "a".repeat(64) },
    modules: {
      fifo_top: { name: "fifo_top", blackbox: false, source, wires: {}, ports: { data: scopePort }, instances: {
        u_fifo: { type: "fifo", source, pins: { din: { ...scopePort, bits: [7] } } },
        op: { type: "$not", source, pins: { A: { ...scopePort, bits: [6] } } },
      } },
      fifo: { name: "fifo", blackbox: false, source, ports: { din: { ...scopePort, bits: [6] } }, wires: {}, instances: {} },
    },
  };
  if (call.url.pathname === designPath) return json({ ...designView, head_revision_id: head });
  if (call.url.pathname === structurePath) return json(structureView(emptyDraft ? {
    ...structureDocument, blocks: {}, nets: {}, block_order: [], net_order: [],
  } : structureDocument));
  if (call.url.pathname === `${designPath}/revisions/${revision}/rtl-index`) {
    return json({ revision_id: revision, status: "READY", index, artifact: null });
  }
  return unexpected(call);
}

it("opens a populated revision canvas on an empty draft and keeps draft editing separate", async () => {
  const { calls } = mount(call => indexedCanvas(call, true));
  await screen.findByText("2 blocks · 1 connections");
  expect(screen.queryByRole("button", { name: "Save structure draft" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Module RTL" }));
  expect(screen.getByText("3 blocks · 2 connections")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Architecture" }));
  fireEvent.click(screen.getByRole("button", { name: /u_fifo/ }));
  expect(screen.getByRole("button", { name: "Module RTL" }).getAttribute("aria-pressed")).toBe("true");
  expect(screen.getByRole("button", { name: /^u_fifo$/ }).getAttribute("aria-current")).toBe("location");
  expect(screen.getByRole("link", { name: /Open RTL source/ }).getAttribute("href")).toContain(`revision=${indexedRevision}`);
  fireEvent.click(screen.getByRole("button", { name: "Open structure draft" }));
  expect((screen.getByRole("button", { name: "Save structure draft" }) as HTMLButtonElement).disabled).toBe(true);
  expect(calls.every(call => call.method === "GET")).toBe(true);
});

it("opens a source cross-probe in a fixed older revision and traces the selected signal in its module", async () => {
  const search = `?rtlRevision=${indexedRevision}&rtlScope=u_fifo&rtlSignal=din`;
  const { calls } = mount(call => indexedCanvas(call, false, "c".repeat(32)), true, false, search);
  await screen.findByRole("heading", { name: "din" });
  expect(screen.getByRole("button", { name: "Module RTL" }).getAttribute("aria-pressed")).toBe("true");
  fireEvent.click(screen.getByRole("button", { name: "Trace across hierarchy" }));
  await screen.findByText("fifo_top / data");
  expect(calls.filter(call => call.url.pathname.endsWith("/rtl-index")).map(call => call.url.pathname)).toEqual([
    `${designPath}/revisions/${indexedRevision}/rtl-index`,
  ]);
});

it("sends saved region IDs without sharing source and never calls the whole-diagram endpoint", async () => {
  const { calls } = mount(call => {
    if (call.url.pathname.endsWith("/region-advice")) return json({
      scope_checksum: "fixture", revision_id: null, model_state: "unavailable", facts: [], targets: [], items: [],
      proposal: null,
    });
    return reads(call) ?? unexpected(call);
  }, true, true);
  await canvasReady();
  fireEvent.click(screen.getByRole("button", { name: "Select area" }));
  const canvas = screen.getByTestId("blocks-canvas");
  fireEvent.pointerDown(canvas, { button: 0, pointerId: 1, clientX: 1, clientY: 1 });
  fireEvent.pointerMove(canvas, { pointerId: 1, clientX: 1000, clientY: 700 });
  fireEvent.pointerUp(canvas, { button: 0, pointerId: 1, clientX: 1000, clientY: 700 });
  fireEvent.click(await screen.findByRole("button", { name: "Ask AI about this area" }));
  const panel = within(screen.getByRole("complementary", { name: "Selection Copilot" }));
  fireEvent.change(panel.getByRole("textbox", { name: "Question about this selection" }), { target: { value: "What drives these ports?" } });
  expect((panel.getByRole("button", { name: "Ask for RTL changes" }) as HTMLButtonElement).disabled).toBe(true);
  fireEvent.click(panel.getByRole("button", { name: "Analyze selection" }));
  await panel.findByText(/AI unavailable/);
  const req = calls.find(call => call.url.pathname.endsWith("/region-advice"));
  expect(JSON.parse(String(req?.body))).toMatchObject({
    scope_id: null, block_ids: ["b2"], net_ids: [], structure_version: 2, share_source: false,
    binding: null, intent: "analyze",
  });
  expect(calls.some(call => call.url.pathname.endsWith("/canvas/advice"))).toBe(false);
});

it("shows the frozen RTL preview before sending explicit confirmation and links the new Revision", async () => {
  const base = "b".repeat(32), next = "e".repeat(32), proposal = "f".repeat(32);
  const { calls } = mount(call => {
    if (call.method === "GET" && call.url.pathname === designPath) return json({ ...designView, head_revision_id: base });
    if (call.url.pathname.endsWith("/region-advice")) return json({
      revision_id: base, model_state: "available", facts: [], targets: [], items: [], summary: "One local change",
      proposal: { proposal_id: proposal, base_revision_id: base, preview_checksum: "fixture-checksum", verified: false,
        target: { path: "rtl/fifo.sv", first_line: 5, last_line: 5, origin: "external" },
        before: "before", after: "after", diff: "-before +after", expires_at: "2099-01-01T00:00:00Z" },
    });
    if (call.url.pathname.endsWith(`/region-proposals/${proposal}/confirm`)) return json({
      created: true, revision: { revision_id: next, parent_revision_id: base, seq: 2 },
    }, 201);
    return reads(call) ?? unexpected(call);
  }, true, true);
  await canvasReady();
  fireEvent.click(screen.getByRole("button", { name: "Select area" }));
  const canvas = screen.getByTestId("blocks-canvas");
  fireEvent.pointerDown(canvas, { button: 0, pointerId: 1, clientX: 1, clientY: 1 });
  fireEvent.pointerMove(canvas, { pointerId: 1, clientX: 1000, clientY: 700 });
  fireEvent.pointerUp(canvas, { button: 0, pointerId: 1, clientX: 1000, clientY: 700 });
  fireEvent.click(await screen.findByRole("button", { name: "Ask AI about this area" }));
  const panel = within(screen.getByRole("complementary", { name: "Selection Copilot" }));
  fireEvent.change(panel.getByRole("textbox", { name: "Question about this selection" }), { target: { value: "Suggest a patch" } });
  fireEvent.click(panel.getByRole("checkbox", { name: /Share selected RTL excerpts/ }));
  fireEvent.click(panel.getByRole("button", { name: "Ask for RTL changes" }));
  expect(await panel.findByText(/Unverified · rtl\/fifo\.sv/)).toBeTruthy();
  expect(calls.some(call => call.url.pathname.endsWith("/confirm"))).toBe(false);
  fireEvent.click(panel.getByRole("button", { name: "Confirm & create revision" }));
  expect((await screen.findByRole("link", { name: "View Revision" })).getAttribute("href")).toContain(`?revision=${next}`);
  const confirm = calls.find(call => call.url.pathname.endsWith("/confirm"));
  expect(confirm?.headers.get("Idempotency-Key")).toBe(proposal);
  expect(JSON.parse(String(confirm?.body))).toEqual({ preview_checksum: "fixture-checksum", confirmed: true });
  expect(calls.filter(call => call.method !== "GET").map(call => call.url.pathname)).toEqual([
    `${designPath}/region-advice`, `${designPath}/region-proposals/${proposal}/confirm`,
  ]);
});

it("opens the assistant, explains an unregistered diagram and carries the answer into a change request", async () => {
  const { calls } = mount((call) => {
    if (call.url.pathname.endsWith("/canvas/advice")) return json({
      summary: "The producer drives the consumer.",
      items: [{ title: "Check the link", detail: "Keep the widths aligned.", severity: "info", basis: "wiring" }],
      provenance: "test", mode: "scripted",
    });
    if (call.url.pathname.endsWith("/diagram-sketch")) return json({
      design_key: designId,
      summary: "Keep a single producer.",
      blocks: [{ id: "m1", name: "producer", kind: "register", width: 8, ports: [] }],
      nets: [], assumptions: [], provenance: "test", spec_source: "requirement",
    });
    return reads(call) ?? json({}, 404);
  }, true, true);
  await canvasReady();
  fireEvent.click(screen.getByRole("button", { name: "AI Design Copilot" }));
  const dialog = within(screen.getByRole("complementary", { name: "AI Design Copilot" }));
  expect(dialog.getByRole("link", { name: /Open Copilot in physical design/ }).getAttribute("href"))
    .toBe(root + "/designs/" + designId + "/implementation?copilot=1");
  fireEvent.change(dialog.getByRole("textbox", { name: "Question" }), { target: { value: "Explain these connections" } });
  fireEvent.click(dialog.getByRole("button", { name: "Ask" }));
  const answer = await dialog.findByText("The producer drives the consumer.");
  expect(calls.some((call) => typeof call.body === "string" && call.body.includes('"focus_module_id":null'))).toBe(true);
  fireEvent.click(within(answer.closest('[role="status"]') as HTMLElement).getByRole("button", { name: "Ask for changes" }));
  const requirement = dialog.getByRole("textbox", { name: "What would you like to change?" }) as HTMLTextAreaElement;
  expect(requirement.value).toContain("Keep the widths aligned.");
  fireEvent.click(dialog.getByRole("button", { name: "Propose diagram changes" }));
  await dialog.findByText("Keep a single producer.");
  expect((dialog.getByRole("button", { name: "Apply candidate to canvas" }) as HTMLButtonElement).disabled).toBe(true);
  fireEvent.keyDown(requirement, { key: "Escape" });
  expect(screen.queryByRole("complementary", { name: "AI Design Copilot" })).toBeNull();
  await canvasReady();
});
/** 让画布变脏的最小操作：清空是两步确认，不需要真实指针事件。 */
async function makeDirty(): Promise<void> {
  fireEvent.click(screen.getByRole("button", { name: "More actions" }));
  fireEvent.click(screen.getByRole("menuitem", { name: "Clear canvas" }));
  fireEvent.click(screen.getByRole("menuitem", { name: "Confirm clear canvas" }));
  await screen.findByText("The canvas is empty locally. Save to write an empty structure draft.");
}

it("draws the saved structure and keeps Save disabled until something changes", async () => {
  const { calls } = mount((call) => reads(call) ?? unexpected(call));
  await canvasReady();

  expect(screen.getByRole("heading", { name: "FIFO core" })).toBeTruthy();
  expect(screen.getByText(/2 blocks · 1 nets in this scope/)).toBeTruthy();
  expect(screen.queryByText("Unsaved local edits")).toBeNull();
  expect((screen.getByRole("button", { name: "Save structure draft" }) as HTMLButtonElement).disabled).toBe(true);
  for (const call of calls) {
    expect(call.headers.get("Accept")).toBe(IDE_MEDIA_TYPE);
    expect(call.method).toBe("GET");
  }
});

it("keeps gate primitives behind RTL and traces only branches from the selected driver port", async () => {
  const gate = structureBlock({
    ...consumer, id: "b3", name: "and_gate", gate: "and",
  });
  const monitor = structureBlock({ ...consumer, id: "b4", name: "monitor" });
  const monitorBranch: StructureNet = { ...wire, id: "n3", to: { block: "b4", port: "p1" } };
  const document: StructureDocument = {
    ...structureDocument,
    blocks: {
      ...structureDocument.blocks,
      b1: { ...producer, ports: [...producer.ports, { id: "p2", name: "other", direction: "output", width: 8 }] },
      b3: gate,
      b4: monitor,
      b5: structureBlock({ ...consumer, id: "b5", name: "independent" }),
    },
    nets: {
      ...structureDocument.nets,
      n2: { ...wire, id: "n2", to: { block: "b3", port: "p1" } },
      n3: monitorBranch,
      n4: { ...wire, id: "n4", from: { block: "b1", port: "p2" }, to: { block: "b5", port: "p1" } },
    },
    block_order: ["b1", "b2", "b3", "b4", "b5"],
    net_order: ["n1", "n2", "n3", "n4"],
    cursor: { block: 5, net: 4 },
  };
  const { calls } = mount(call => call.method === "GET" && call.url.pathname === structurePath
    ? json(structureView(document), 200, { ETag: '"structure-etag-1"' })
    : reads(call) ?? unexpected(call));
  await canvasReady();

  expect(screen.getByRole("button", { name: "Architecture" }).getAttribute("aria-pressed")).toBe("true");
  expect(screen.queryByRole("button", { name: /and_gate$/ })).toBeNull();
  expect(screen.getByText("1 gates · 1 branches hidden")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "producer.q → consumer.d" }));
  expect(screen.getByText("Loads in this view (2)")).toBeTruthy();
  expect(screen.getByRole("button", { name: "monitor.d, input · 8 bit" })).toBeTruthy();
  expect(screen.queryByRole("button", { name: /independent.d, input/ })).toBeNull();
  expect((screen.getByRole("button", { name: "Remove net" }) as HTMLButtonElement).disabled).toBe(true);

  fireEvent.click(screen.getByRole("button", { name: "Show in RTL" }));
  expect(screen.getByRole("button", { name: /and_gate$/ })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "producer.q → consumer.d" }));
  expect(screen.getByText("Loads in this view (3)")).toBeTruthy();
  expect(screen.getByRole("button", { name: "and_gate.d, input · 8 bit" })).toBeTruthy();
  expect((screen.getByRole("button", { name: "Save structure draft" }) as HTMLButtonElement).disabled).toBe(true);
  expect(calls.every(call => call.method === "GET")).toBe(true);
});

it("saves with the ETag the structure read returned and adopts the new version", async () => {
  const { calls } = mount((call) => {
    if (call.method === "PUT" && call.url.pathname === structurePath) {
      return json(structureView({ ...structureDocument, blocks: {}, nets: {}, block_order: [], net_order: [] }, 3),
        200, { ETag: '"structure-etag-2"' });
    }
    return reads(call) ?? unexpected(call);
  });
  await canvasReady();
  await makeDirty();

  const save = screen.getByRole("button", { name: "Save structure draft" }) as HTMLButtonElement;
  expect(save.disabled).toBe(false);
  fireEvent.click(save);

  expect(await screen.findByText(/^Saved structure draft v3\./)).toBeTruthy();
  const put = calls.find((call) => call.method === "PUT")!;
  expect(put.url.pathname).toBe(structurePath);
  expect(put.headers.get("If-Match")).toBe('"structure-etag-1"');
  expect(JSON.parse(String(put.body))).toMatchObject({
    schema: "rtl-structure@1",
    design_id: designId,
    presence: "present",
    blocks: {},
    nets: {},
  });
  expect(screen.getByText("Saved through v3.")).toBeTruthy();
});

it("reports a stale draft and never claims the save went through", async () => {
  const { calls } = mount((call) => {
    if (call.method === "PUT" && call.url.pathname === structurePath) {
      return json({ code: "PRECONDITION_FAILED", message: "结构已变化" }, 412);
    }
    return reads(call) ?? unexpected(call);
  });
  await canvasReady();
  await makeDirty();
  fireEvent.click(screen.getByRole("button", { name: "Save structure draft" }));

  const stale = await screen.findByText(/The structure draft changed since it was read/);
  expect(stale.getAttribute("role")).toBe("alert");
  // 状态码就写在这句提示里，而不是只在下方的 CapabilityNotice 里出现一次。
  expect(stale.textContent).toMatch(/\(412\)/);
  expect(screen.getByText("PRECONDITION_FAILED (412)")).toBeTruthy();
  expect(screen.queryByText(/^Saved structure draft/)).toBeNull();
  expect(calls.filter((call) => call.method === "PUT")).toHaveLength(1);
});

it("keeps the server-recorded block configuration when the canvas renames a block", async () => {
  const { calls } = mount((call) => {
    if (call.method === "PUT" && call.url.pathname === structurePath) {
      return json(structureView(structureDocument, 3), 200, { ETag: '"structure-etag-2"' });
    }
    return reads(call) ?? unexpected(call);
  });
  await canvasReady();

  fireEvent.click(screen.getByRole("button", { name: /producer$/ }));
  fireEvent.change(await screen.findByLabelText("Name"), { target: { value: "producer_x" } });
  fireEvent.click(screen.getByRole("button", { name: "Save structure draft" }));

  await screen.findByText(/^Saved structure draft v3\./);
  const body = JSON.parse(String(calls.find((call) => call.method === "PUT")!.body)) as StructureDocument;
  // configuration 是服务端写的，画布从不编辑它；往返一次必须原样回去。
  expect(body.blocks["b1"]).toMatchObject({ name: "producer_x", configuration: { drive: 12 }, external_source: null });
  expect(body.nets["n1"]).toEqual(wire);
});

it("blocks the save when the server would reject the canvas", async () => {
  const { calls } = mount((call) => reads(call) ?? unexpected(call));
  await canvasReady();

  fireEvent.click(screen.getByRole("button", { name: /producer$/ }));
  fireEvent.change(await screen.findByLabelText("Name"), { target: { value: "9bad" } });

  // 诊断详情在右栏 Checks 页签；阻断计数始终在工具条/状态栏可见。
  fireEvent.click(screen.getByRole("tab", { name: "Checks" }));
  expect(await screen.findByText("Server would reject this save")).toBeTruthy();
  expect(screen.getByText(/name must match/)).toBeTruthy();
  expect(screen.getByText("1 blocking issue(s)")).toBeTruthy();
  expect((screen.getByRole("button", { name: "Save structure draft" }) as HTMLButtonElement).disabled).toBe(true);
  expect(calls.every((call) => call.method === "GET")).toBe(true);
});

it("goes read-only without any write when the draft holds an external block", async () => {
  const external = structureBlock({ id: "b3", name: "ip_core", kind: "external",
    external_source: { path: "rtl/ip_core.sv", checksum: `sha256:${"a".repeat(64)}`, module: "ip_core" } });
  const { calls } = mount((call) => {
    if (call.method === "GET" && call.url.pathname === structurePath) {
      return json(structureView({
        ...structureDocument,
        blocks: { b3: external, b2: consumer },
        block_order: ["b3", "b2"],
        nets: {},
        net_order: [],
      }), 200, { ETag: '"structure-etag-1"' });
    }
    return reads(call) ?? unexpected(call);
  });

  expect(await screen.findByRole("heading", { name: "Read-only structure" })).toBeTruthy();
  expect(screen.getByText(/constructions the canvas cannot draw/)).toBeTruthy();
  expect(screen.getByText(/uses the "external" kind/)).toBeTruthy();
  expect(screen.getByText(/pinned to external source/)).toBeTruthy();
  expect(screen.getByText(/The draft on the server was not changed\./)).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Save structure draft" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Clear canvas" })).toBeNull();
  expect(calls.every((call) => call.method === "GET")).toBe(true);
});

it("does not substitute an empty canvas when the draft is unreadable", async () => {
  const { calls } = mount((call) => {
    if (call.method === "GET" && call.url.pathname === structurePath) {
      return json(structureView({ ...structureDocument, schema: "rtl-structure@2" }), 200,
        { ETag: '"structure-etag-1"' });
    }
    return reads(call) ?? unexpected(call);
  });

  expect(await screen.findByText(/could not be read as rtl-structure@1/)).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Save structure draft" })).toBeNull();
  expect(screen.queryByRole("button", { name: /producer$/ })).toBeNull();
  expect(calls.every((call) => call.method === "GET")).toBe(true);
});

it("blocks a mismatched draft identity and recovers with a fresh read without writing", async () => {
  let attempts = 0;
  const { calls } = mount((call) => {
    if (call.url.pathname === structurePath && ++attempts === 1) {
      return json(structureView({ ...structureDocument, design_id: "a".repeat(32) }));
    }
    return reads(call) ?? unexpected(call);
  });
  await screen.findByText(/different design/);
  expect(screen.queryByRole("button", { name: "Save structure draft" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Reload from server" }));
  await canvasReady();
  expect(attempts).toBe(2);
  expect(calls.every((call) => call.method === "GET")).toBe(true);
});

it("validates, generates and applies with the freshly read source ETag", async () => {
  const { calls } = mount((call) => {
    const { method, url } = call;
    if (method === "POST" && url.pathname === validatePath) return json(validationView);
    if (method === "POST" && url.pathname === generatePath) return json(previewView, 201);
    if (method === "GET" && url.pathname === draftPath) {
      return json(sourceView, 200, { ETag: '"source-etag-9"' });
    }
    if (method === "POST" && url.pathname === applyPath) return json(applyView, 201);
    return reads(call) ?? unexpected(call);
  });
  await canvasReady();
  openGenerationDock();

  fireEvent.click(screen.getByRole("button", { name: "Validate saved structure" }));
  expect(await screen.findByText("rejected")).toBeTruthy();
  expect(screen.getByText(/producer has no clock port/)).toBeTruthy();
  const validate = calls.find((call) => call.method === "POST" && call.url.pathname === validatePath)!;
  expect(validate.body).toBeUndefined();

  fireEvent.change(screen.getByLabelText(/Generation requirement/), {
    target: { value: "Derive the FIFO top module from the saved structure." },
  });
  fireEvent.click(screen.getByRole("button", { name: "Generate preview" }));
  await screen.findByText(/Preview g{6}/);
  const generate = calls.find((call) => call.method === "POST" && call.url.pathname === generatePath)!;
  expect(generate.headers.get("Idempotency-Key")).toBeTruthy();
  expect(JSON.parse(String(generate.body))).toEqual({
    schema: 1,
    requirement: "Derive the FIFO top module from the saved structure.",
  });
  expect(await screen.findByText(/already exists in the source draft/)).toBeTruthy();

  fireEvent.click(screen.getByRole("button", { name: "Apply preview to the source draft" }));
  expect(await screen.findByText(/^Applied 1 generated file\(s\) into source draft v6/)).toBeTruthy();
  const apply = calls.find((call) => call.method === "POST" && call.url.pathname === applyPath)!;
  expect(apply.headers.get("If-Match")).toBe('"source-etag-9"');
  // 两个写操作的前置条件不同，幂等键也必须各自独立。
  const generateKey = generate.headers.get("Idempotency-Key")!;
  const applyKey = apply.headers.get("Idempotency-Key")!;
  expect(generateKey).toMatch(/^[0-9a-f-]{36}$/);
  expect(applyKey).toMatch(/^[0-9a-f-]{36}$/);
  expect(applyKey).not.toBe(generateKey);
  expect(JSON.parse(String(apply.body))).toEqual({
    schema: 1,
    generation_id: previewView.generation_id,
    source: previewView.source,
    structure: previewView.structure,
    entry_file: "rtl/fifo_top.sv",
    overwrite: false,
  });
});

it("reuses one idempotency key while the same generation is retried", async () => {
  const keys: string[] = [];
  const { calls } = mount((call) => {
    const { method, url } = call;
    if (method === "POST" && url.pathname === generatePath) {
      keys.push(call.headers.get("Idempotency-Key") ?? "");
      return keys.length === 1
        ? json({ code: "GENERATION_FAILED", message: "the generator timed out" }, 502)
        : json(previewView, 201);
    }
    return reads(call) ?? unexpected(call);
  });
  await canvasReady();
  openGenerationDock();

  fireEvent.change(screen.getByLabelText(/Generation requirement/), {
    target: { value: "Derive the FIFO top module from the saved structure." },
  });
  fireEvent.click(screen.getByRole("button", { name: "Generate preview" }));
  // CapabilityNotice 展示的是 `code (status)`，服务端的 message 不外露。
  await screen.findByText("GENERATION_FAILED (502)");
  fireEvent.click(screen.getByRole("button", { name: "Generate preview" }));
  await screen.findByText(/Preview g{6}/);

  expect(keys).toHaveLength(2);
  expect(keys[0]).toBe(keys[1]);
  expect(calls.some((call) => call.method === "POST" && call.url.pathname === applyPath)).toBe(false);
});

it("refuses to apply a preview whose source precondition already moved", async () => {
  const moved: IdeSourceDraftView = {
    ...sourceView,
    source_version: 6,
    checksum: `sha256:${"b".repeat(64)}`,
  };
  const { calls } = mount((call) => {
    const { method, url } = call;
    if (method === "POST" && url.pathname === generatePath) return json(previewView, 201);
    if (method === "GET" && url.pathname === draftPath) return json(moved, 200, { ETag: '"source-etag-10"' });
    return reads(call) ?? unexpected(call);
  });
  await canvasReady();
  openGenerationDock();

  fireEvent.change(screen.getByLabelText(/Generation requirement/), {
    target: { value: "Derive the FIFO top module from the saved structure." },
  });
  fireEvent.click(screen.getByRole("button", { name: "Generate preview" }));
  await screen.findByText(/Preview g{6}/);
  fireEvent.click(screen.getByRole("button", { name: "Apply preview to the source draft" }));

  expect(await screen.findByText(/The source draft changed after this preview/)).toBeTruthy();
  expect(calls.some((call) => call.method === "POST" && call.url.pathname === applyPath)).toBe(false);
});

it("renders every write entry but keeps a read-only role from using them", async () => {
  const { calls } = mount((call) => reads(call) ?? unexpected(call), false);
  await canvasReady();
  openGenerationDock();

  expect(screen.getByText(/cannot save it/)).toBeTruthy();
  expect((screen.getByRole("button", { name: "Save structure draft" }) as HTMLButtonElement).disabled).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "More actions" }));
  expect((screen.getByRole("menuitem", { name: "Clear canvas" }) as HTMLButtonElement).disabled).toBe(true);
  expect((screen.getByRole("button", { name: "Add block" }) as HTMLButtonElement).disabled).toBe(true);
  expect((screen.getByRole("button", { name: "Generate preview" }) as HTMLButtonElement).disabled).toBe(true);
  expect(calls.every((call) => call.method === "GET")).toBe(true);
});

it("stages a browser-saved diagram without writing either server draft or changing the local original", async () => {
  const local = readStructure({ ...structureDocument, blocks: {
    ...structureDocument.blocks, b2: { ...consumer, name: "browser_copy" },
  } }, { design: designId })!.doc!;
  const key = `${DRAFT_KEY_PREFIX}${designId}`;
  const bytes = encodeDraft(local, 123);
  localStorage.setItem(key, bytes);
  const { calls } = mount(call => reads(call) ?? unexpected(call));
  await canvasReady();
  fireEvent.click(screen.getByText("Import local draft"));
  fireEvent.click(screen.getByRole("button", { name: "Refresh local drafts" }));
  const picker = await screen.findByLabelText("Local draft");
  fireEvent.change(picker, { target: { value: `localstorage:${designId}` } });
  fireEvent.click(screen.getByRole("button", { name: "Preview selected diagram" }));
  expect(screen.queryByRole("button", { name: /browser_copy$/ })).toBeNull();
  fireEvent.click(screen.getByLabelText(/Replace the canvas with the imported diagram/));
  fireEvent.click(screen.getByRole("button", { name: "Apply imported diagram" }));
  await screen.findByRole("button", { name: /browser_copy$/ });
  expect(localStorage.getItem(key)).toBe(bytes);
  expect(calls.every(call => call.method === "GET")).toBe(true);
});

it("discloses the dropped server configuration before an import replaces the canvas", async () => {
  const imported = {
    schema: 2,
    design: designId,
    blocks: { z9: { ...producer, id: "z9", name: "imported" } },
    nets: {},
    block_order: ["z9"],
    net_order: [],
    cursor: { block: 1, net: 0 },
  };
  const { calls } = mount((call) => {
    if (call.method === "PUT" && call.url.pathname === structurePath) {
      return json(structureView(structureDocument, 3), 200, { ETag: '"structure-etag-2"' });
    }
    return reads(call) ?? unexpected(call);
  });
  await canvasReady();

  const file = new File([JSON.stringify(imported)], "diagram.json", { type: "application/json" });
  fireEvent.change(screen.getByLabelText(/Import diagram JSON/), { target: { files: [file] } });

  const notice = await screen.findByText(/drop the server-side configuration recorded for 1 block\(s\)/);
  const applyButton = screen.getByRole("button", { name: "Apply imported diagram" }) as HTMLButtonElement;
  expect(applyButton.disabled).toBe(true);
  const checkbox = screen.getByLabelText(/Replace the canvas with the imported diagram/);
  // 这句披露必须长在确认勾选的 label 里，否则用户可以不看就点 Apply。
  expect(notice.closest("label")).toBe(checkbox.closest("label"));
  fireEvent.click(checkbox);
  expect((screen.getByRole("button", { name: "Apply imported diagram" }) as HTMLButtonElement).disabled).toBe(false);

  fireEvent.click(applyButton);
  expect(await screen.findByText(/Imported diagram loaded locally/)).toBeTruthy();
  // 确认之前只能有读请求：导入本身绝不碰服务端。
  expect(calls.every((call) => call.method === "GET")).toBe(true);
  const canvasBlock = await screen.findByRole("button", { name: /imported$/ });
  expect(canvasBlock).toBeTruthy();
  expect(screen.queryByRole("button", { name: /producer$/ })).toBeNull();

  fireEvent.click(screen.getByRole("button", { name: "Save structure draft" }));
  await screen.findByText(/^Saved structure draft v3\./);
  const body = JSON.parse(String(calls.find((call) => call.method === "PUT")!.body)) as StructureDocument;
  expect(Object.keys(body.blocks)).toEqual(["z9"]);
  // 导入的块没有服务端侧表，configuration 只能落成空对象。
  expect(body.blocks["z9"]).toMatchObject({ name: "imported", configuration: {} });
});

it("discards a staged import and keeps showing the saved draft", async () => {
  const imported = {
    schema: 2,
    design: designId,
    blocks: {},
    nets: {},
    block_order: [],
    net_order: [],
    cursor: { block: 0, net: 0 },
  };
  const { calls } = mount((call) => reads(call) ?? unexpected(call));
  await canvasReady();

  fireEvent.change(screen.getByLabelText(/Import diagram JSON/), {
    target: { files: [new File([JSON.stringify(imported)], "empty.json", { type: "application/json" })] },
  });
  await screen.findByRole("button", { name: "Discard import" });
  fireEvent.click(screen.getByRole("button", { name: "Discard import" }));

  expect(await screen.findByText("The staged import was discarded. The canvas still shows the saved draft.")).toBeTruthy();
  expect(screen.getByRole("button", { name: /producer$/ })).toBeTruthy();
  expect(calls.every((call) => call.method === "GET")).toBe(true);
});

it("rejects a JSON file that is not a canvas diagram", async () => {
  mount((call) => reads(call) ?? unexpected(call));
  await canvasReady();

  fireEvent.change(screen.getByLabelText(/Import diagram JSON/), {
    target: { files: [new File([JSON.stringify({ schema: 1, modules: [] })], "legacy.json", { type: "application/json" })] },
  });
  await waitFor(() => expect(screen.getByText(/not a canvas diagram \(schema 2\)/)).toBeTruthy());
  expect(screen.queryByRole("button", { name: "Apply imported diagram" })).toBeNull();
});

it("collapses the panels and resizes the inspector from the keyboard", async () => {
  mount((call) => reads(call) ?? unexpected(call));
  await canvasReady();
  const shellEl = document.querySelector(".canvas-shell") as HTMLElement;

  fireEvent.click(screen.getByRole("button", { name: "Collapse the structure explorer" }));
  expect(shellEl.className).toContain("canvas-shell-explorer-collapsed");
  const explorer = within(screen.getByRole("complementary", { name: "Structure explorer" }));
  // 折叠只收窄不摘掉：侧栏还在，但块列表不再占位。
  expect(explorer.queryByText("producer")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Expand the structure explorer" }));
  expect(within(screen.getByRole("complementary", { name: "Structure explorer" })).getByText("producer")).toBeTruthy();

  const splitter = screen.getByRole("separator", { name: "Resize the inspector panel" });
  expect(splitter.getAttribute("aria-valuenow")).toBe("320");
  // 分隔条在右栏左侧：向左才是加宽。
  fireEvent.keyDown(splitter, { key: "ArrowLeft" });
  expect(splitter.getAttribute("aria-valuenow")).toBe("344");
  expect(shellEl.style.getPropertyValue("--canvas-rail-now")).toBe("344px");
  fireEvent.keyDown(splitter, { key: "End" });
  expect(splitter.getAttribute("aria-valuenow")).toBe("640");
  fireEvent.keyDown(splitter, { key: "Home" });
  expect(splitter.getAttribute("aria-valuenow")).toBe("240");

  fireEvent.click(screen.getByRole("button", { name: "Collapse the inspector panel" }));
  expect(shellEl.className).toContain("canvas-shell-rail-collapsed");
  expect(screen.queryByRole("separator")).toBeNull();
  expect((screen.getByRole("button", { name: "Reset panel layout" }) as HTMLButtonElement).disabled).toBe(false);
  fireEvent.click(screen.getByRole("button", { name: "Expand the inspector panel" }));
  expect(screen.getByRole("separator", { name: "Resize the inspector panel" })).toBeTruthy();

  fireEvent.click(screen.getByRole("button", { name: "Reset panel layout" }));
  await screen.findByText(/Panel layout reset to the default widths/);
  expect(screen.getByRole("separator", { name: "Resize the inspector panel" }).getAttribute("aria-valuenow")).toBe("320");
});

it("starts from a stored panel layout instead of the defaults", async () => {
  window.localStorage.setItem("cda.canvas.shell",
    JSON.stringify({ explorerCollapsed: true, railCollapsed: true, railWidth: 420 }));
  mount((call) => reads(call) ?? unexpected(call));
  await screen.findByRole("heading", { name: "Structure canvas" });

  const shellEl = document.querySelector(".canvas-shell") as HTMLElement;
  expect(shellEl.className).toContain("canvas-shell-explorer-collapsed");
  expect(shellEl.className).toContain("canvas-shell-rail-collapsed");
  fireEvent.click(screen.getByRole("button", { name: "Expand the structure explorer" }));
  await screen.findByRole("button", { name: /producer$/ });
  fireEvent.click(screen.getByRole("button", { name: "Expand the inspector panel" }));
  expect(shellEl.style.getPropertyValue("--canvas-rail-now")).toBe("420px");
});

it("ignores a malformed stored layout rather than half applying it", async () => {
  window.localStorage.setItem("cda.canvas.shell", JSON.stringify({ explorerCollapsed: "yes", railWidth: 420 }));
  mount((call) => reads(call) ?? unexpected(call));
  await canvasReady();

  const shellEl = document.querySelector(".canvas-shell") as HTMLElement;
  expect(shellEl.className).not.toContain("collapsed");
  expect(shellEl.style.getPropertyValue("--canvas-rail-now")).toBe("");
});

it("says so when the browser refuses to store the panel layout", async () => {
  const spy = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
    throw new Error("quota exceeded");
  });
  mount((call) => reads(call) ?? unexpected(call));
  await canvasReady();

  fireEvent.click(screen.getByRole("button", { name: "Collapse the structure explorer" }));
  expect(await screen.findByText(/refused to store the panel layout/)).toBeTruthy();
  // 写不进去也不能让折叠本身失效：这只是记不住，不是不能折叠。
  expect((document.querySelector(".canvas-shell") as HTMLElement).className).toContain("canvas-shell-explorer-collapsed");
  spy.mockRestore();
});

it("reports no full screen instead of pretending when the API is absent", async () => {
  mount((call) => reads(call) ?? unexpected(call));
  await canvasReady();

  const button = screen.getByRole("button", { name: "Full screen the workspace" });
  fireEvent.click(button);
  expect(await screen.findByText(/does not expose the Fullscreen API/)).toBeTruthy();
  expect(button.getAttribute("aria-pressed")).toBe("false");
});

it("follows document.fullscreenElement rather than its own call", async () => {
  let element: Element | null = null;
  Object.defineProperty(document, "fullscreenElement", { configurable: true, get: () => element });
  const proto = HTMLElement.prototype as unknown as {
    requestFullscreen: () => Promise<void>;
  };
  proto.requestFullscreen = async function (this: HTMLElement): Promise<void> { element = this; };
  const exit = document.exitFullscreen as unknown as (() => Promise<void>) | undefined;
  document.exitFullscreen = async (): Promise<void> => { element = null; };
  try {
    mount((call) => reads(call) ?? unexpected(call));
    await canvasReady();

    fireEvent.click(screen.getByRole("button", { name: "Full screen the workspace" }));
    expect(await screen.findByText(/is full screen\. Press Escape/)).toBeTruthy();
    const dock = screen.getByRole("button", { name: "Dock the workspace" });
    expect(dock.getAttribute("aria-pressed")).toBe("true");
    fireEvent.click(dock);
    await screen.findByText(/docked again/);
    expect((screen.getByRole("button", { name: "Full screen the workspace" })).getAttribute("aria-pressed")).toBe("false");
  } finally {
    delete (HTMLElement.prototype as unknown as { requestFullscreen?: unknown }).requestFullscreen;
    if (exit !== undefined) { document.exitFullscreen = exit; } else { delete (document as unknown as { exitFullscreen?: unknown }).exitFullscreen; }
    Reflect.deleteProperty(document, "fullscreenElement");
  }
});

it("asks before leaving the canvas with unsaved edits", async () => {
  const { calls } = mount((call) => reads(call) ?? unexpected(call));
  await canvasReady();
  await makeDirty();
  const nav = screen.getByRole("navigation", { name: "Design sections" });

  fireEvent.click(within(nav).getByRole("link", { name: "Files" }));
  expect(screen.getByRole("alertdialog")).toBeTruthy();
  expect(screen.getByText(/discards the unsaved canvas edits/)).toBeTruthy();
  // 停在画布：本地清空与撤销栈都还在，也没有偷偷写盘。
  expect(screen.getByText("The canvas is empty locally. Save to write an empty structure draft.")).toBeTruthy();
  expect(calls.every((call) => call.method === "GET")).toBe(true);

  fireEvent.click(screen.getByRole("button", { name: "Discard and continue" }));
  expect(await screen.findByText("Files page body")).toBeTruthy();
});

it("re-seeds the canvas from the refetched draft after Reload", async () => {
  // 浏览器里命中的缺陷：reload() 只把 epoch 加一，而那一轮渲染的 seed 还是旧读数（页内
  // Save 不刷新 loaded.data），编辑器按旧草稿重播种；新读数到达时 key 已不再变化，画布就
  // 永远停在旧内容上。这里用「读到空草稿 → Reload 后读到别处写入的版本」复现同一时序。
  let structureReads = 0;
  const { calls } = mount((call) => {
    if (call.method === "PUT" && call.url.pathname === structurePath) {
      return json(structureView(structureDocument, 4), 200, { ETag: '"structure-etag-3"' });
    }
    if (call.method === "GET" && call.url.pathname === structurePath) {
      structureReads += 1;
      if (structureReads === 1) {
        return json(structureView({ ...structureDocument, blocks: {}, nets: {}, block_order: [], net_order: [] }, 2),
          200, { ETag: '"structure-etag-1"' });
      }
      return json({ ...structureView(structureDocument, 3), checksum: `sha256:${"9".repeat(64)}` },
        200, { ETag: '"structure-etag-2"' });
    }
    return reads(call) ?? unexpected(call);
  });
  await screen.findByText(/0 blocks · 0 nets in this scope/);

  fireEvent.click(screen.getByRole("button", { name: "Reload from server" }));
  await canvasReady();
  expect(structureReads).toBe(2);
  expect(screen.getByText(/2 blocks · 1 nets in this scope/)).toBeTruthy();

  // 重新播种必须把新 ETag 一起带进来，否则下一次保存还拿着已作废的 If-Match 去撞 412。
  await makeDirty();
  fireEvent.click(screen.getByRole("button", { name: "Save structure draft" }));
  await screen.findByText(/^Saved structure draft v4\./);
  const put = calls.filter((call) => call.method === "PUT").at(-1)!;
  expect(put.headers.get("If-Match")).toBe('"structure-etag-2"');
});
