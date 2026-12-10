/**
 * Design Canvas：IDE v1 结构草稿（rtl-structure@1）的一级画布入口。
 *
 * 与 legacy `/canvas` 的 DraftEditor 不同，这里不碰本地 IndexedDB 草稿：图本身就是
 * 服务端版本化资产，读写都走 ETag + If-Match，画布只是它的一个可编辑视图。
 *
 * 三条不得让步的规则：
 * 1. 服务端返回的结构若含画布无法表达的构造（external 块、inout 端口/顶层方向），
 *    整页进入只读并逐条说明，绝不「丢掉这些块然后保存」冒称内容与服务器一致。
 * 2. 保存前必须过本地预检（structureProblems）。预检不过就禁用 Save——服务端 422
 *    只会给一句汇总错误，用户找不到是哪根线出的问题。
 * 3. 校验与生成读的是服务端已保存的草稿，不是本页未保存的画布，所以顺序固定
 *    Save → Validate → Generate → Apply，且 Apply 前重新读回源码草稿确认版本没动。
 */
import { useEffect, useMemo, useRef, useState, type CSSProperties } from "react";
import { Link } from "react-router-dom";

import type { IdeDesignClient, IdeGenerationApplyRequest, IdeGenerationPreview, IdeStructureDraftView, IdeStructureValidate } from "../api/ideDesigns";
import { ApiError } from "../api/shared";
import { BlockCanvas } from "../components/blockdiagram/BlockCanvas";
import { BlockInspector } from "../components/blockdiagram/BlockInspector";
import { CommandPalette, type PaletteCommand } from "../components/blockdiagram/CommandPalette";
import { useBlockEditor, type BlockEditor } from "../components/blockdiagram/useBlockEditor";
import { CapabilityNotice } from "../components/CapabilityNotice";
import { DesignShell } from "../components/design/DesignShell";
import { RtlEditor } from "../components/design/RtlEditor";
import { UnsavedChangesDialog } from "../components/UnsavedChangesDialog";
import { useAbortableLoad } from "../hooks/useAbortableLoad";
import { useAction } from "../hooks/useAction";
import { useUnsavedGuard } from "../hooks/useUnsavedGuard";
import {
  RAIL_DEFAULT_WIDTH,
  RAIL_MAX_WIDTH,
  RAIL_MIN_WIDTH,
  RAIL_STEP,
  useCanvasShell,
  useFullscreenWorkspace,
} from "../hooks/useCanvasShell";
import { useOperationKey } from "../hooks/useOperationKey";
import { hasChildren, parseDoc } from "../lib/blockdiagram/doc";
import { kindLabel } from "../lib/blockdiagram/kinds";
import { docToStructure, readStructure, structureProblems } from "../lib/blockdiagram/structure";
import type { BlockExtras, StructureDocument } from "../lib/blockdiagram/structure";
import { placeTool, SELECT_TOOL, type CanvasTool } from "../lib/blockdiagram/tools";
import type { CanvasDoc, CanvasIssue } from "../lib/blockdiagram/types";
import { triggerDownload } from "../lib/download";
import { MODULE_LIBRARY } from "../lib/rtlDesign";

const MIN_REQUIREMENT = 8;
const MAX_REQUIREMENT = 4000;

interface StructureSeed {
  doc: CanvasDoc;
  etag: string | null;
  version: number;
  checksum: string;
  semanticChecksum: string;
  presence: "present" | "legacy_absent";
  extras: Record<string, BlockExtras>;
  caveats: string[];
}

interface StagedImport {
  doc: CanvasDoc;
  /** 替换后会被丢掉的服务端块配置数量。 */
  dropped: number;
}

function isStale(cause: unknown): boolean {
  return cause instanceof ApiError && (cause.status === 412 || cause.status === 409);
}

function designLink(root: string, designId: string, tab: string): string {
  return `${root}/designs/${encodeURIComponent(designId)}/${tab}`;
}

/** 左栏：搜索 + 层级进入 + 当前 scope 的块/线列表，点击即选中并居中到画布。 */
function CanvasExplorer({ editor, query, setQuery, collapsed, onToggle }: {
  editor: BlockEditor;
  query: string;
  setQuery: (value: string) => void;
  collapsed: boolean;
  onToggle: () => void;
}) {
  const needle = query.trim().toLowerCase();
  const blocks = editor.blocks.filter((block) => needle === "" || block.name.toLowerCase().includes(needle));
  const netLabel = (netId: string): string => {
    const net = editor.doc.nets[netId];
    if (net === undefined) return netId;
    const from = editor.doc.blocks[net.from.block];
    const to = editor.doc.blocks[net.to.block];
    const fp = from?.ports.find((port) => port.id === net.from.port)?.name ?? net.from.port;
    const tp = to?.ports.find((port) => port.id === net.to.port)?.name ?? net.to.port;
    return `${from?.name ?? "?"}.${fp} → ${to?.name ?? "?"}.${tp}`;
  };
  const nets = editor.nets.filter((net) => needle === "" || netLabel(net.id).toLowerCase().includes(needle));
  const selected = new Set(editor.selection.blocks);

  // 折叠时只留一条窄栏而不是抹掉：搜索词、选中、当前 scope 都还在编辑器里，展开即回到原样。
  if (collapsed) {
    return <aside className="blocks-rail blocks-rail-left blocks-rail-collapsed" aria-label="Structure explorer">
      <button type="button" className="button small" onClick={onToggle}
        aria-label="Expand the structure explorer" title="Expand the structure explorer">{">"}</button>
    </aside>;
  }

  return <aside className="blocks-rail blocks-rail-left" aria-label="Structure explorer">
    <div className="blocks-rail-title-row">
      <p className="blocks-rail-title">Structure</p>
      <span className="muted">{Object.keys(editor.doc.blocks).length} blocks · {Object.keys(editor.doc.nets).length} nets</span>
      <button type="button" className="button small" onClick={onToggle}
        aria-label="Collapse the structure explorer" title="Collapse the structure explorer">{"<"}</button>
    </div>
    <label className="field">
      <span>Search</span>
      <input type="search" value={query} placeholder="block or net name"
        onChange={(event) => setQuery(event.target.value)} />
    </label>
    <nav className="blocks-breadcrumb" aria-label="Scope breadcrumb">
      <button type="button" className={`blocks-breadcrumb-item${editor.scopeId === null ? " blocks-scope-current" : ""}`}
        onClick={() => editor.setScope(null)}>root</button>
      {editor.scopePath.map((block) => <button key={block.id} type="button"
        className={`blocks-breadcrumb-item${block.id === editor.scopeId ? " blocks-scope-current" : ""}`}
        onClick={() => editor.setScope(block.id)}>{block.name}</button>)}
    </nav>
    <p className="blocks-subtitle">Blocks in this scope ({blocks.length})</p>
    {blocks.length === 0 ? <p className="muted blocks-rail-note">No block matches this search in the current scope.</p> : (
      <ul className="blocks-tree-root">
        {blocks.map((block) => <li key={block.id} className={`blocks-tree-row${selected.has(block.id) ? " blocks-tree-row-active" : ""}`}>
          <button type="button" className="blocks-tree-label" onClick={() => {
            editor.setSelection({ blocks: [block.id], net: null });
            editor.centerOnBlock(block.id);
          }}>
            <span className="blocks-tree-kind">{kindLabel(block.kind)}</span>
            <span className="blocks-tree-name">{block.name}</span>
          </button>
          {hasChildren(editor.doc, block.id) ? <button type="button" className="blocks-tree-enter"
            title="Enter subgraph" onClick={() => editor.setScope(block.id)}>›</button> : null}
        </li>)}
      </ul>
    )}
    <p className="blocks-subtitle">Connections in this scope ({nets.length})</p>
    {nets.length === 0 ? <p className="muted blocks-rail-note">No connection matches this search in the current scope.</p> : (
      <ul className="blocks-issue-list">
        {nets.map((net) => <li key={net.id}>
          <button type="button" className="blocks-issue-row" onClick={() => {
            editor.setSelection({ blocks: [], net: net.id });
            editor.centerOnNet(net.id);
          }}><span className="mono">{netLabel(net.id)}</span></button>
        </li>)}
      </ul>
    )}
  </aside>;
}

/**
 * 竖直分隔条：指针拖动与键盘都能调宽。
 *
 * 值域由 clamp 后的常量给出，拖不出 0 宽；键盘是这里的无障碍主路径，
 * 所以 Home/End 直接跳到两端，双击回到默认宽度。
 */
function RailSplitter({ width, onWidth }: { width: number; onWidth: (value: number) => void }) {
  const drag = useRef<{ x: number; width: number } | null>(null);
  return <div className="canvas-splitter" role="separator" aria-orientation="vertical" tabIndex={0}
    aria-label="Resize the inspector panel" aria-valuenow={width}
    aria-valuemin={RAIL_MIN_WIDTH} aria-valuemax={RAIL_MAX_WIDTH}
    onKeyDown={(event) => {
      // 分隔条在右栏左侧：往左拖才是加宽右栏。
      if (event.key === "ArrowLeft") { event.preventDefault(); onWidth(width + RAIL_STEP); }
      else if (event.key === "ArrowRight") { event.preventDefault(); onWidth(width - RAIL_STEP); }
      else if (event.key === "Home") { event.preventDefault(); onWidth(RAIL_MIN_WIDTH); }
      else if (event.key === "End") { event.preventDefault(); onWidth(RAIL_MAX_WIDTH); }
    }}
    onPointerDown={(event) => {
      drag.current = { x: event.clientX, width };
      const move = (moveEvent: PointerEvent): void => {
        const start = drag.current;
        if (start !== null) onWidth(start.width - (moveEvent.clientX - start.x));
      };
      const stop = (): void => {
        drag.current = null;
        window.removeEventListener("pointermove", move);
        window.removeEventListener("pointerup", stop);
      };
      window.addEventListener("pointermove", move);
      window.addEventListener("pointerup", stop);
    }}
    onDoubleClick={() => onWidth(RAIL_DEFAULT_WIDTH)} />;
}

/** 右栏下半：画布自检问题与服务端提交预检来源不同，必须分节而不是混成一个列表。 */
function DiagnosticsPanel({ issues, problems, caveats, onLocate }: {
  issues: readonly CanvasIssue[];
  problems: readonly string[];
  caveats: readonly string[];
  onLocate: (issue: CanvasIssue) => void;
}) {
  const groups = useMemo(() => {
    const byBlock = new Map<string, CanvasIssue[]>();
    for (const issue of issues) {
      const key = issue.block_id ?? "canvas";
      const list = byBlock.get(key) ?? [];
      list.push(issue);
      byBlock.set(key, list);
    }
    return [...byBlock.entries()];
  }, [issues]);

  return <section className="blocks-issues" aria-labelledby="canvas-diagnostics">
    <div className="blocks-rail-title-row">
      <p className="blocks-rail-title" id="canvas-diagnostics">Diagnostics</p>
      <span className="blocks-issue-counts">
        <span className="badge badge-bad">{issues.filter((issue) => issue.severity === "error").length} errors</span>
        <span className="badge badge-warn">{issues.filter((issue) => issue.severity === "warning").length} warnings</span>
      </span>
    </div>
    {issues.length === 0 ? <p className="muted blocks-rail-note">The canvas checker found nothing in this scope.</p> : (
      <ul className="blocks-issue-list">
        {groups.map(([blockId, items]) => <li key={blockId}>
          <p className="blocks-issue-group"><span className="blocks-issue-title mono">{blockId}</span></p>
          <ul className="blocks-issue-items">
            {items.map((issue) => <li key={issue.id}>
              <button type="button" className="blocks-issue-row" onClick={() => onLocate(issue)}>
                <span className={`badge ${issue.severity === "error" ? "badge-bad" : issue.severity === "warning" ? "badge-warn" : "badge-info"}`}>{issue.severity}</span>
                <span>{issue.message}</span>
              </button>
            </li>)}
          </ul>
        </li>)}
      </ul>
    )}
    {problems.length === 0 ? <p className="muted blocks-rail-note">The canvas passes the server structure preflight.</p> : <>
      <p className="blocks-subtitle">Server would reject this save</p>
      <ul className="blocks-issue-items">
        {problems.map((problem) => <li key={problem} className="blocks-issue-row">
          <span className="badge badge-bad">reject</span><span>{problem}</span>
        </li>)}
      </ul>
    </>}
    {caveats.length === 0 ? null : <>
      <p className="blocks-subtitle">Editor limits on this draft</p>
      <ul className="blocks-issue-items">
        {caveats.map((line) => <li key={line} className="blocks-issue-row">{line}</li>)}
      </ul>
    </>}
  </section>;
}

/** Save → Validate → Generate → Apply 的联动区；所有结论只回显服务端返回的字段。 */
function GenerationPanel({ ide, designId, canManage, savedVersion }: {
  ide: IdeDesignClient;
  designId: string;
  canManage: boolean;
  savedVersion: number;
}) {
  const [requirement, setRequirement] = useState("");
  const [validation, setValidation] = useState<IdeStructureValidate | null>(null);
  const [preview, setPreview] = useState<IdeGenerationPreview | null>(null);
  const [selectedFile, setSelectedFile] = useState("");
  const [entryFile, setEntryFile] = useState("");
  const [overwrite, setOverwrite] = useState(false);
  const [applied, setApplied] = useState<string | null>(null);
  const action = useAction();
  const key = useOperationKey();
  const trimmed = requirement.trim();
  const requirementOk = trimmed.length >= MIN_REQUIREMENT && trimmed.length <= MAX_REQUIREMENT;
  const previewFile = preview?.files.find((file) => file.path === selectedFile) ?? preview?.files[0] ?? null;

  useEffect(() => {
    // 结构草稿一旦推进，之前那次校验/生成的前置条件就作废，不能继续拿来点 Apply。
    setValidation(null);
    setPreview(null);
  }, [savedVersion]);

  function validate() {
    void action.perform(() => ide.validateStructure(designId), (result) => setValidation(result.body));
  }

  function generate() {
    if (!requirementOk) return;
    void action.perform(
      () => ide.generate(designId, trimmed, key.get(`generate:${designId}:${trimmed}`)),
      (result) => {
        setPreview(result.body);
        setSelectedFile(result.body.files[0]?.path ?? "");
        setEntryFile(result.body.entry_suggestion ?? "");
        setApplied(null);
        key.clear();
      },
    );
  }

  function apply() {
    if (!preview) return;
    const claim: IdeGenerationApplyRequest = {
      schema: 1,
      generation_id: preview.generation_id,
      source: preview.source,
      structure: preview.structure,
      entry_file: entryFile.trim() || preview.entry_suggestion,
      overwrite,
    };
    const generationId = preview.generation_id;
    void action.perform(async () => {
      // If-Match 只能来自刚读到的源码草稿；预览之后草稿动过就必须重新生成。
      const current = await ide.sourceDraft(designId);
      if (!current.etag) {
        throw new Error("The source draft response carried no ETag, so the generation cannot be applied safely.");
      }
      if (current.body.source_version !== preview.source.version || current.body.checksum !== preview.source.checksum) {
        throw new Error("The source draft changed after this preview. Generate again before applying.");
      }
      return ide.applyGeneration(designId, claim, current.etag,
        key.get(`apply:${designId}:${generationId}:${claim.entry_file ?? ""}:${overwrite}`));
    }, (result) => {
      const view = result.body;
      key.clear();
      setPreview(null);
      setApplied(`Applied ${view.applied.length} generated file(s) into source draft v${view.source_version}`
        + `${view.replaced.length > 0 ? `, replacing ${view.replaced.join(", ")}` : ""}`
        + `${view.divergent.length > 0 ? `; files that diverged before apply: ${view.divergent.join(", ")}` : ""}.`);
    });
  }

  return <section className="panel stack" aria-labelledby="canvas-generation">
    <h2 id="canvas-generation">Derive RTL from the saved structure</h2>
    <CapabilityNotice error={action.error} capability="Structure generation" />
    <p className="muted">
      Validation and generation read the structure draft the server currently holds (v{savedVersion}),
      not the unsaved canvas above.
    </p>
    <div className="row wrap">
      <button type="button" className="button" onClick={validate} disabled={action.busy}>
        Validate saved structure
      </button>
      {validation ? <span className={`badge ${validation.ok ? "badge-ok" : "badge-bad"}`}>{validation.ok ? "derivable" : "rejected"}</span> : null}
    </div>
    {validation ? <div className="stack">
      <p role="status">{validation.ok
        ? "The server can derive a top module from the saved structure."
        : "The server rejected the saved structure as a generation input."}</p>
      <p className="muted mono">source v{validation.source.version} · structure v{validation.structure.version} · {validation.structure.checksum}</p>
      <p className="muted mono">semantic {validation.structure_semantic_checksum}</p>
      {validation.diagnostics.length > 0 ? <ul className="plain-list">
        {validation.diagnostics.map((line) => <li key={line} className="inline-error">{line}</li>)}
      </ul> : <p className="muted">No diagnostics returned.</p>}
    </div> : null}
    <label className="field">
      <span>Generation requirement ({MIN_REQUIREMENT}–{MAX_REQUIREMENT} characters)</span>
      <textarea rows={3} value={requirement} disabled={action.busy}
        onChange={(event) => setRequirement(event.target.value.slice(0, MAX_REQUIREMENT))} />
    </label>
    <div className="row wrap">
      <button type="button" className="button button-primary" onClick={generate}
        disabled={!canManage || !requirementOk || action.busy}>Generate preview</button>
      {!canManage ? <span className="muted">Your role can read this design but cannot generate.</span> : null}
    </div>
    {preview ? <div className="stack">
      <p role="status">
        Preview {preview.generation_id} from {preview.provenance}
        {preview.model ? ` using ${preview.model}` : ""} · spec source {preview.spec_source} · attempt {preview.attempts}.
      </p>
      <p className="muted">Pinned to source draft v{preview.source.version} and structure draft v{preview.structure.version}.</p>
      {preview.checks.length > 0 ? <ul className="plain-list">{preview.checks.map((line) => <li key={line}>{line}</li>)}</ul> : null}
      {preview.warnings.length > 0 ? <ul className="plain-list">
        {preview.warnings.map((line) => <li key={line} className="muted">{line}</li>)}</ul> : null}
      {preview.conflicts.length > 0 ? <ul className="plain-list">
        {preview.conflicts.map((line) => <li key={line} role="alert" className="inline-error">{line}</li>)}</ul> : null}
      <label className="field">
        <span>Candidate file</span>
        <select value={previewFile?.path ?? ""} onChange={(event) => setSelectedFile(event.target.value)}>
          {preview.files.map((file) => <option key={file.path} value={file.path}>{file.path}</option>)}
        </select>
      </label>
      {previewFile ? <RtlEditor file={{ path: previewFile.path, role: "source", text: previewFile.text }}
        onChange={() => undefined} disabled /> : null}
      <div className="row wrap">
        <label className="field"><span>Entry file</span>
          <input type="text" value={entryFile} maxLength={240} disabled={action.busy}
            placeholder={preview.entry_suggestion ?? "keep the draft entry"}
            onChange={(event) => setEntryFile(event.target.value)} /></label>
        <label className="blocks-check">
          <input type="checkbox" checked={overwrite} disabled={action.busy} onChange={(event) => setOverwrite(event.target.checked)} />
          <span>Overwrite existing draft files with the same path</span>
        </label>
      </div>
      <button type="button" className="button button-primary" onClick={apply} disabled={!canManage || action.busy}>
        Apply preview to the source draft
      </button>
    </div> : null}
    {applied ? <p role="status">{applied}</p> : null}
  </section>;
}

/** 结构里含画布无法表达的构造：不进编辑器，只列出事实与出路。 */
function ReadOnlyStructure({ root, designId, structure, unsupported }: {
  root: string;
  designId: string;
  structure: IdeStructureDraftView;
  unsupported: readonly string[];
}) {
  const blocks = Object.values(structure.draft.blocks);
  const nets = Object.values(structure.draft.nets);
  return <section className="panel stack" aria-labelledby="canvas-readonly">
    <h2 id="canvas-readonly">Read-only structure</h2>
    <p className="muted">
      Structure draft v{structure.structure_version} · semantic {structure.semantic_checksum.slice(0, 18)}…
    </p>
    <p role="alert">
      This structure contains constructions the canvas cannot draw. Editing it here would silently drop them,
      so the canvas and every write entry are disabled. The draft on the server was not changed.
    </p>
    <ul className="plain-list">
      {unsupported.map((line) => <li key={line} className="inline-error">{line}</li>)}
    </ul>
    <p>{blocks.length} blocks and {nets.length} connections are recorded in this draft.</p>
    <table className="table table-tight">
      <thead><tr><th>Block</th><th>Kind</th><th>Ports</th><th>Parent</th></tr></thead>
      <tbody>
        {structure.draft.block_order.map((id) => {
          const block = structure.draft.blocks[id];
          if (block === undefined) return null;
          return <tr key={id}>
            <td className="mono">{block.name}</td>
            <td>{block.kind}</td>
            <td>{block.ports.map((port) => `${port.name} (${port.direction}, ${port.width})`).join(", ") || "none"}</td>
            <td className="mono">{block.parent_id ?? "root"}</td>
          </tr>;
        })}
      </tbody>
    </table>
    <div className="row wrap">
      <Link className="button" to={designLink(root, designId, "files")}>Edit the draft files</Link>
      <Link className="button" to={designLink(root, designId, "revisions")}>Restore an earlier revision</Link>
    </div>
  </section>;
}

function StructureWorkspace({ ide, root, designId, canManage, seed, initialDoc, initialDirty, initialStatus, staged, onConfirmImport, onDiscardImport }: {
  ide: IdeDesignClient;
  root: string;
  designId: string;
  canManage: boolean;
  seed: StructureSeed;
  initialDoc: CanvasDoc;
  /** 导入替换会重挂载编辑器，dirty 与提示必须跟着带进来，否则 Save 会被锁死。 */
  initialDirty: boolean;
  initialStatus: string;
  staged: StagedImport | null;
  onConfirmImport: () => void;
  onDiscardImport: () => void;
}) {
  const [dirty, setDirty] = useState(initialDirty);
  const [tool, setTool] = useState<CanvasTool>(SELECT_TOOL);
  const [query, setQuery] = useState("");
  const [palette, setPalette] = useState(false);
  const [status, setStatus] = useState(initialStatus);
  const [confirmClear, setConfirmClear] = useState(false);
  const [acceptImport, setAcceptImport] = useState(false);
  const [savedVersion, setSavedVersion] = useState(seed.version);
  const head = useRef({ etag: seed.etag, version: seed.version, checksum: seed.checksum, semantic: seed.semanticChecksum });
  const action = useAction();
  const readOnly = !canManage;
  const shell = useCanvasShell();
  const shellRef = useRef<HTMLDivElement | null>(null);
  const fullscreen = useFullscreenWorkspace(shellRef);
  const guard = useUnsavedGuard(dirty, (target) => `Opening ${target} discards the unsaved canvas edits.`);

  const editor = useBlockEditor("fifo", {
    hosted: { initialDoc, onChange: (next) => { setDirty(true); setAcceptImport(false); void next; } },
  });

  const problems = useMemo(
    () => structureProblems(editor.doc, { designId, extras: seed.extras }),
    [editor.doc, designId, seed.extras],
  );
  const stale = isStale(action.error);
  const configuredBlocks = useMemo(
    () => Object.values(seed.extras).filter((entry) => Object.keys(entry.configuration).length > 0).length,
    [seed.extras],
  );
  const emptyCanvas = Object.keys(initialDoc.blocks).length === 0;

  function note(message: string): void {
    setStatus(message);
  }

  function save(): void {
    const etag = head.current.etag;
    if (!etag) {
      note("The structure draft response carried no ETag, so it cannot be saved safely.");
      return;
    }
    const document: StructureDocument = docToStructure(editor.doc, { designId, extras: seed.extras });
    void action.perform(
      () => ide.saveStructureDraft(designId, document, etag),
      (saved) => {
        head.current = {
          etag: saved.etag,
          version: saved.body.structure_version,
          checksum: saved.body.checksum,
          semantic: saved.body.semantic_checksum,
        };
        setSavedVersion(saved.body.structure_version);
        setDirty(false);
        note(`Saved structure draft v${saved.body.structure_version}. Semantic ${saved.body.semantic_checksum}.`);
      },
    );
  }

  const commands = useMemo<PaletteCommand[]>(() => [
    { id: "save", label: "Save structure draft", hint: "PUT rtl-structure@1", run: save },
    { id: "fit", label: "Fit diagram to content", run: () => editor.fitToContent() },
    { id: "layout", label: "Run auto layout", run: () => { void editor.runLayout(); } },
    { id: "undo", label: "Undo diagram edit", run: () => editor.undo() },
    { id: "redo", label: "Redo diagram edit", run: () => editor.redo() },
    { id: "root", label: "Go to root scope", run: () => editor.setScope(null) },
    { id: "select-all", label: "Select all blocks in this scope", run: () => editor.selectAll() },
    { id: "export", label: "Export diagram as JSON", run: () => triggerDownload(
      new Blob([editor.exportJson()], { type: "application/json" }), `${designId}-structure.json`) },
  ], [editor, designId]);

  // MODULE_LIBRARY 本身就不含 io：输入/输出引脚单独用两个放置工具表达。
  const placing = tool.mode === "place" ? tool : null;

  return <>
    <div className="blocks-page">
      <div className="blocks-toolbar">
        <div className="blocks-toolbar-row">
          <div className="blocks-toolbar-group">
            <button type="button" className="button small" aria-pressed={tool.mode === "select"}
              onClick={() => setTool(SELECT_TOOL)}>Select</button>
            <label className="field">
              <span className="sr-only">Block type to place</span>
              <select value={placing !== null && placing.kind !== "io" ? placing.kind : ""} disabled={readOnly}
                onChange={(event) => {
                  const choice = MODULE_LIBRARY.find((entry) => entry.kind === event.target.value);
                  if (choice) setTool(placeTool(choice.kind));
                }}>
                <option value="">Place block…</option>
                {MODULE_LIBRARY.map((entry) => <option key={entry.kind} value={entry.kind}>{entry.label}</option>)}
              </select>
            </label>
            <button type="button" className="button small" disabled={readOnly}
              aria-pressed={placing !== null && placing.kind === "io" && placing.io === "input"}
              onClick={() => setTool(placeTool("io", "input"))}>Input pin</button>
            <button type="button" className="button small" disabled={readOnly}
              aria-pressed={placing !== null && placing.kind === "io" && placing.io === "output"}
              onClick={() => setTool(placeTool("io", "output"))}>Output pin</button>
          </div>
          <div className="blocks-toolbar-group">
            <button type="button" className="button small" disabled={!editor.canUndo} onClick={editor.undo}>Undo</button>
            <button type="button" className="button small" disabled={!editor.canRedo} onClick={editor.redo}>Redo</button>
            <button type="button" className="button small" onClick={() => editor.fitToContent()}>Fit</button>
            <button type="button" className="button small" disabled={editor.layoutRunning}
              onClick={() => { void editor.runLayout(); }}>{editor.layoutRunning ? "Laying out…" : "Auto layout"}</button>
            <button type="button" className="button small" onClick={() => setPalette(true)}>Commands</button>
          </div>
          <div className="blocks-toolbar-group">
            {/* 全屏状态只认 document.fullscreenElement，浏览器不给 API 时那句提示会记下原因。 */}
            <button type="button" className="button small" aria-pressed={fullscreen.active}
              onClick={() => { void fullscreen.toggle().then(note); }}>
              {fullscreen.active ? "Dock the workspace" : "Full screen the workspace"}
            </button>
            <button type="button" className="button small" disabled={!shell.railDirty} onClick={() => {
              shell.resetLayout();
              note("Panel layout reset to the default widths and both panels are open.");
            }}>Reset panel layout</button>
          </div>
          <div className="blocks-toolbar-group">
            <button type="button" className="button small" onClick={() => {
              triggerDownload(new Blob([editor.exportJson()], { type: "application/json" }), `${designId}-structure.json`);
              note("Exported the canvas as a diagram JSON file. The saved draft was not changed.");
            }}>Export JSON</button>
            <button type="button" className="button small" disabled={readOnly} onClick={() => {
              if (!confirmClear) {
                setConfirmClear(true);
                note("Clear the whole canvas? Press Clear canvas again to confirm.");
                return;
              }
              setConfirmClear(false);
              editor.clearDiagram();
              note("The canvas is empty locally. Save to write an empty structure draft.");
            }}>{confirmClear ? "Confirm clear canvas" : "Clear canvas"}</button>
            <button type="button" className="button button-primary" onClick={save}
              disabled={readOnly || !dirty || problems.length > 0 || action.busy}>Save structure draft</button>
            <span className="muted">{readOnly ? "Your role can read this structure but cannot save it."
              : dirty ? "Unsaved local edits" : `Saved through v${head.current.version}.`}</span>
            {problems.length > 0 ? <span className="badge badge-bad">{problems.length} blocking issue(s)</span> : null}
          </div>
        </div>
        {/* 画布不写本地草稿存储，离开本页就是丢弃全部本地编辑（撤销栈也一起没）。 */}
        <UnsavedChangesDialog guard={guard} />
        {staged ? <div className="blocks-toolbar-row">
          <div className="blocks-toolbar-group">
            <label className="blocks-check">
              <input type="checkbox" checked={acceptImport} onChange={(event) => setAcceptImport(event.target.checked)} />
              <span>Replace the canvas with the imported diagram
                {staged.dropped > 0 ? ` and drop the server-side configuration recorded for ${staged.dropped} block(s)` : ""}</span>
            </label>
            <button type="button" className="button small" disabled={!acceptImport || readOnly} onClick={() => {
              onConfirmImport();
            }}>Apply imported diagram</button>
            <button type="button" className="button small" onClick={() => {
              onDiscardImport();
              setAcceptImport(false);
              note("The staged import was discarded. The canvas still shows the saved draft.");
            }}>Discard import</button>
          </div>
        </div> : null}
        {status !== "" ? <p className="blocks-notice" role="status">{status}</p> : null}
        {shell.remembered ? null : <p className="blocks-hint" role="alert">
          The browser refused to store the panel layout, so it will go back to the defaults on reload.
        </p>}
        {confirmClear ? <p className="blocks-hint" role="alert">
          Clearing only empties the local canvas. Save writes the empty structure draft; use Reload to get the saved one back.
        </p> : null}
        {emptyCanvas ? <p className="blocks-hint" role="status">
          {seed.presence === "legacy_absent"
            ? "This design has no saved structure yet. Place blocks here and save to create structure draft v1."
            : "The saved structure for this scope is empty. Place blocks and save to fill it in."}
        </p> : null}
      </div>

      <div ref={shellRef} className={`blocks-body canvas-shell${shell.explorerCollapsed ? " canvas-shell-explorer-collapsed" : ""}${shell.railCollapsed ? " canvas-shell-rail-collapsed" : ""}`}
        style={shell.railDirty && !shell.railCollapsed
          ? { "--canvas-rail-now": `${shell.railWidth}px` } as CSSProperties : undefined}>
        <CanvasExplorer editor={editor} query={query} setQuery={setQuery}
          collapsed={shell.explorerCollapsed} onToggle={shell.toggleExplorer} />
        <div className="blocks-stage workspace-draft-diagram">
          {/* Minimap 由 BlockCanvas 内部渲染，这里再放一个会重叠出两个缩略图。 */}
          <BlockCanvas editor={editor} tool={tool} onToolChange={setTool} onCommandPalette={() => setPalette(true)}
            keyboardScope="canvas" />
        </div>
        {shell.railCollapsed ? null : <RailSplitter width={shell.railWidth} onWidth={shell.setRailWidth} />}
        {shell.railCollapsed ? <aside className="blocks-rail blocks-rail-right blocks-rail-collapsed" aria-label="Inspector and diagnostics">
          <button type="button" className="button small" onClick={shell.toggleRail}
            aria-label="Expand the inspector panel" title="Expand the inspector panel">{"<"}</button>
        </aside> : <aside className="blocks-rail blocks-rail-right" aria-label="Inspector and diagnostics">
          <div className="blocks-rail-title-row">
            <p className="blocks-rail-title">Inspector</p>
            <button type="button" className="button small" onClick={shell.toggleRail}
              aria-label="Collapse the inspector panel" title="Collapse the inspector panel">{">"}</button>
          </div>
          <BlockInspector editor={editor} />
          <DiagnosticsPanel issues={editor.issues} problems={problems} caveats={seed.caveats} onLocate={(issue) => {
            if (issue.net_id !== undefined) {
              editor.setSelection({ blocks: [], net: issue.net_id });
              editor.centerOnNet(issue.net_id);
              return;
            }
            if (issue.block_id !== null) {
              editor.setSelection({ blocks: [issue.block_id], net: null });
              editor.centerOnBlock(issue.block_id);
            }
          }} />
          {configuredBlocks > 0 ? <p className="blocks-rail-note">
            {configuredBlocks} block(s) carry server-recorded configuration. The canvas keeps it byte-for-byte on save.
          </p> : null}
        </aside>}
      </div>

      <div className="blocks-status">
        <span>{editor.blocks.length} blocks · {editor.nets.length} nets in this scope</span>
        <span className="blocks-zoom">{editor.zoomPercent}%</span>
        <span className="muted mono">structure v{head.current.version}</span>
        <span className="muted mono">semantic {head.current.semantic.slice(0, 18)}…</span>
        <Link to={designLink(root, designId, "overview")}>← Design overview</Link>
      </div>
    </div>

    {palette ? <CommandPalette commands={commands} onClose={() => setPalette(false)} /> : null}
    {stale ? <p role="alert" className="inline-error">
      The structure draft changed since it was read ({action.error instanceof ApiError ? action.error.status : "conflict"}).
      Reload from server and retry; your local edits were not written.
    </p> : null}
    <CapabilityNotice error={action.error} capability="Structure save" />
    <GenerationPanel ide={ide} designId={designId} canManage={canManage} savedVersion={savedVersion} />
  </>;
}

export function DesignCanvasPage({ ide, root, canManage, designId }: {
  ide: IdeDesignClient;
  root: string;
  canManage: boolean;
  designId: string;
}) {
  const [epoch, setEpoch] = useState(0);
  const [staged, setStaged] = useState<StagedImport | null>(null);
  const [applied, setApplied] = useState<{ doc: CanvasDoc; token: number; note: string } | null>(null);
  const [importNote, setImportNote] = useState("");
  const loaded = useAbortableLoad(
    (signal) => Promise.all([ide.design(designId, signal), ide.structureDraft(designId, signal)]),
    [ide, designId],
  );
  const structure = loaded.data?.[1].body ?? null;

  const parsed = useMemo(
    () => structure ? readStructure(structure.draft, { design: designId }) : null,
    [structure, designId],
  );
  const unsupported = parsed?.unsupported ?? [];

  const seed = useMemo<StructureSeed | null>(() => {
    if (!structure || parsed === null || parsed.doc === null || unsupported.length > 0) return null;
    return {
      doc: parsed.doc,
      etag: loaded.data?.[1].etag ?? null,
      version: structure.structure_version,
      checksum: structure.checksum,
      semanticChecksum: structure.semantic_checksum,
      presence: parsed.document.presence,
      extras: parsed.extras,
      caveats: parsed.caveats,
    };
  }, [structure, parsed, unsupported.length, loaded.data]);

  const initialDoc = applied?.doc ?? seed?.doc ?? null;
  /**
   * key 里必须带上服务端读数的身份：`reload()` 只把 epoch 加一，而点击那一轮渲染里 seed
   * 还是**上一次**的读数（页内 Save 不会刷新 loaded.data），编辑器于是按旧草稿重新播种；
   * 等新读数到达时 key 已经不再变化，画布就永远停在旧内容上。浏览器里实测命中过——
   * 保存到 v1 后点 Reload，顶部提示已是 v1，画布却是 v0 的空草稿。
   * version 是服务端单调递增的草稿号，checksum 是草稿内容摘要，两者一起构成「该不该重新播种」。
   */
  const editorEpoch = `${designId}:${epoch}:${applied?.token ?? 0}:${seed ? `${seed.version}:${seed.checksum}` : "pending"}`;

  function reload(): void {
    setStaged(null);
    setApplied(null);
    // epoch 仍然要加：服务端内容没变、但本地有未保存编辑时，只有换 key 才能兑现
    // 「Reload 会丢弃本地改动」这句话。
    setEpoch((value) => value + 1);
    loaded.refresh();
  }

  function stageImport(file: File): void {
    const reader = new FileReader();
    reader.onerror = () => setImportNote("The selected file could not be read. Nothing was changed.");
    reader.onload = () => {
      if (!seed) return;
      try {
        const doc = parseDoc(JSON.parse(String(reader.result)));
        if (doc === null) {
          setImportNote("That JSON is not a canvas diagram (schema 2). Nothing was changed.");
          return;
        }
        // 替换后不在新图里的块会连带丢掉服务端记录的配置：这正是必须让用户先看到的确数。
        const dropped = Object.entries(seed.extras).filter(([id, extra]) =>
          doc.blocks[id] === undefined && Object.keys(extra.configuration).length > 0).length;
        setImportNote("");
        setStaged({ doc: { ...doc, design: designId }, dropped });
      } catch {
        setImportNote("That file is not valid JSON. Nothing was changed.");
      }
    };
    reader.readAsText(file);
  }

  return <DesignShell root={root} designId={designId} current="canvas"
    eyebrow="RTL structure" title="Structure canvas"
    description="Blocks and connections saved as this design’s versioned structure draft."
    context={structure ? <>structure draft v{structure.structure_version} · semantic{" "}
      <code>{structure.semantic_checksum.slice(0, 18)}…</code></> : undefined}
    actions={<>
      {seed !== null ? <label className="blocks-check">
        <input type="file" accept=".json,application/json" disabled={!canManage}
          onChange={(event) => {
            const chosen = event.currentTarget.files?.[0];
            event.currentTarget.value = "";
            if (chosen) stageImport(chosen);
          }} />
        <span>Import diagram JSON</span>
      </label> : null}
      <button type="button" className="button" onClick={reload} disabled={loaded.loading}>Reload from server</button>
    </>}>

    <CapabilityNotice error={loaded.error} onRetry={loaded.refresh} capability="Structure draft" />
    {loaded.loading && !loaded.data ? <p role="status">Loading the structure draft…</p> : null}
    {importNote !== "" ? <p role="alert" className="inline-error">{importNote}</p> : null}
    {!canManage ? <p role="status">Your role can view this structure but every write entry is disabled.</p> : null}
    {structure && parsed === null ? <p role="alert">
      The saved structure draft could not be read as rtl-structure@1. Nothing was changed and no empty canvas was
      substituted — inspect the draft through Files or restore an earlier revision.
    </p> : null}
    {structure && parsed !== null && unsupported.length > 0 ? <ReadOnlyStructure
      root={root} designId={designId} structure={structure} unsupported={unsupported} /> : null}
    {seed !== null && initialDoc !== null ? <StructureWorkspace key={editorEpoch} ide={ide} root={root} designId={designId}
      canManage={canManage} seed={seed} initialDoc={initialDoc}
      initialDirty={applied !== null} initialStatus={applied?.note ?? ""} staged={staged}
      onConfirmImport={() => {
        const doc = staged?.doc ?? null;
        if (doc === null) return;
        setStaged(null);
        setApplied((current) => ({
          doc,
          token: (current?.token ?? 0) + 1,
          note: "Imported diagram loaded locally. The saved draft was not changed until you save.",
        }));
      }}
      onDiscardImport={() => setStaged(null)} /> : null}
  </DesignShell>;
}
