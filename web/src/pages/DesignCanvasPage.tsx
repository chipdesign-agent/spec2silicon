/**
 * Design Canvas：IDE v1 结构草稿（rtl-structure@1）的一级画布入口。
 *
 * 新旧设计共用同一画板。资产图的读写采用 ETag + If-Match；旧草稿只读预览，
 * 仅在显式确认后升级。浏览器旧草图只能显式导入，不会自动恢复或写回本地存储。
 *
 * 三条不得让步的规则：
 * 1. 服务端返回的结构若含画布无法表达的构造（external 块、inout 端口/顶层方向），
 *    整页进入只读并逐条说明，绝不「丢掉这些块然后保存」冒称内容与服务器一致。
 * 2. 保存前必须过本地预检（structureProblems）。预检不过就禁用 Save——服务端 422
 *    只会给一句汇总错误，用户找不到是哪根线出的问题。
 * 3. 校验与生成读的是服务端已保存的草稿，不是本页未保存的画布，所以顺序固定
 *    Save → Validate → Generate → Apply，且 Apply 前重新读回源码草稿确认版本没动。
 */
import { useEffect, useMemo, useRef, useState, type CSSProperties, type KeyboardEvent, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";

import type { IdeDesignClient, IdeGenerationApplyRequest, IdeGenerationPreview, IdeStructureDraftView, IdeStructureValidate } from "../api/ideDesigns";
import type { CanvasAdviceDesignId } from "../api/canvasAdvice";
import type { EnterpriseClient, SpaceRefV3 } from "../api/enterprise";
import type { DesignTimelineRunView, WorkspaceClient } from "../api/workspace";
import { ApiError } from "../api/shared";
import { BlockCanvas, type CanvasRegion } from "../components/blockdiagram/BlockCanvas";
import { CanvasToolbar } from "../components/blockdiagram/CanvasToolbar";
import { InfoIcon, KindIcon, PanelLeftIcon, PanelRightIcon, SearchIcon, SparkleIcon } from "../components/blockdiagram/icons";
import { RegionCopilot } from "../components/blockdiagram/RegionCopilot";
import { BlockInspector } from "../components/blockdiagram/BlockInspector";
import { RevisionCanvas } from "../components/blockdiagram/RevisionCanvas";
import type { AssistantIntent } from "../components/AssistantDrawer";
import { CanvasAssistantDrawer } from "../components/blockdiagram/CanvasAssistantDrawer";
import { WorkspaceDock, type DockTab } from "../components/blockdiagram/WorkspaceDock";
import { StatusBarGroup, WorkspaceStatusBar } from "../components/blockdiagram/WorkspaceStatusBar";
import { DesignRunHistoryDock } from "../components/design/DesignRunHistoryDock";
import { CommandPalette, type PaletteCommand } from "../components/blockdiagram/CommandPalette";
import { useBlockEditor, type BlockEditor } from "../components/blockdiagram/useBlockEditor";
import { CapabilityNotice } from "../components/CapabilityNotice";
import { WorkspaceModelPicker } from "../components/WorkspaceModelPicker";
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
import { architectureScope } from "../lib/blockdiagram/architecture";
import { hasChildren, listBlocks, listNets, parseDoc } from "../lib/blockdiagram/doc";
import { buildSceneIndex } from "../lib/blockdiagram/spatial";
import { blocksBounds } from "../lib/blockdiagram/viewport";
import { kindLabel } from "../lib/blockdiagram/kinds";
import { docToStructure, readStructure, structureProblems, STRUCTURE_SCHEMA } from "../lib/blockdiagram/structure";
import type { BlockExtras, StructureDocument } from "../lib/blockdiagram/structure";
import { SELECT_TOOL, type CanvasTool } from "../lib/blockdiagram/tools";
import { createDraftStore } from "../lib/blockdiagram/drafts";
import type { CanvasDoc, CanvasIssue } from "../lib/blockdiagram/types";
import { triggerDownload } from "../lib/download";
import { moduleAt, rtlRevisionHref } from "../lib/rtlIndex";

import { tablistTarget } from "../lib/tablist";
import { useI18n, useT, useTf } from "../i18n/I18nContext";

const MIN_REQUIREMENT = 8;
const MAX_REQUIREMENT = 4000;
const REGISTERED_ADVICE = new Set<string>(["fifo", "async_fifo", "apb", "uart", "spi", "axi_lite"]);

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
function CanvasExplorer({ editor, query, setQuery, collapsed, onToggle, onSelectSignal }: {
  editor: BlockEditor;
  query: string;
  setQuery: (value: string) => void;
  collapsed: boolean;
  onToggle: () => void;
  onSelectSignal: () => void;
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
      <button type="button" className="ws-panel-toggle" onClick={onToggle}
        aria-label="Expand the structure explorer" title="Expand the structure explorer"><PanelLeftIcon size={14} /></button>
    </aside>;
  }

  return <aside className="blocks-rail blocks-rail-left" aria-label="Structure explorer">
    <div className="blocks-rail-title-row">
      <p className="blocks-rail-title">Structure</p>
      <span className="muted">{Object.keys(editor.doc.blocks).length} blocks · {Object.keys(editor.doc.nets).length} nets</span>
      <button type="button" className="ws-panel-toggle" onClick={onToggle}
        aria-label="Collapse the structure explorer" title="Collapse the structure explorer"><PanelLeftIcon size={14} /></button>
    </div>
    <label className="field">
      <span><SearchIcon size={13} /> Search</span>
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
            <KindIcon kind={block.kind} io={block.io_direction} />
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
            onSelectSignal();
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
  const cleanupRef = useRef<(() => void) | null>(null);
  useEffect(() => () => { cleanupRef.current?.(); }, []);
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
      cleanupRef.current?.();
      drag.current = { x: event.clientX, width };
      const move = (moveEvent: PointerEvent): void => {
        const start = drag.current;
        if (start !== null) onWidth(start.width - (moveEvent.clientX - start.x));
      };
      const stop = (): void => {
        drag.current = null;
        window.removeEventListener("pointermove", move);
        window.removeEventListener("pointerup", stop);
        window.removeEventListener("pointercancel", stop);
        cleanupRef.current = null;
      };
      window.addEventListener("pointermove", move);
      window.addEventListener("pointerup", stop);
      window.addEventListener("pointercancel", stop);
      cleanupRef.current = stop;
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
function ReadOnlyStructure({ root, designId, structure, unsupported, ide, revisionId, canManage, onHeadChanged }: {
  root: string;
  designId: string;
  structure: Pick<IdeStructureDraftView, "draft" | "structure_version" | "checksum" | "semantic_checksum">;
  unsupported: readonly string[];
  ide?: IdeDesignClient;
  revisionId: string | null;
  canManage: boolean;
  onHeadChanged: () => void;
}) {
  const [picked, setPicked] = useState<string | null>(null);
  const [created, setCreated] = useState<string | null>(null);
  const blocks = Object.values(structure.draft.blocks);
  const nets = Object.values(structure.draft.nets);
  const block = picked ? structure.draft.blocks[picked] : null;
  return <section className="panel stack" aria-labelledby="canvas-readonly">
    <h2 id="canvas-readonly">Read-only structure</h2>
    <p className="muted">
      Structure draft v{structure.structure_version}{structure.semantic_checksum ? ` · semantic ${structure.semantic_checksum.slice(0, 18)}…` : ""}
    </p>
    <p role="alert">
      This structure contains constructions the canvas cannot draw. Editing it here would silently drop them,
      so editing the structure draft here is disabled. The draft on the server was not changed.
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
            <td className="mono">{block.name}
              {ide ? <button type="button" className="button small" aria-pressed={picked === id}
                onClick={() => setPicked(picked === id ? null : id)}>Ask AI about {block.name}</button> : null}
            </td>
            <td>{block.kind}</td>
            <td>{block.ports.map((port) => `${port.name} (${port.direction}, ${port.width})`).join(", ") || "none"}</td>
            <td className="mono">{block.parent_id ?? "root"}</td>
          </tr>;
        })}
      </tbody>
    </table>
    {ide && block ? <section className="stack" aria-label="Selection Copilot">
      <WorkspaceModelPicker />
      <RegionCopilot key={`${block.id}:${structure.checksum}:${revisionId}`} ide={ide} designId={designId}
        region={{ scope: block.parent_id, blocks: [block.id], nets: [], rect: { x: 0, y: 0, width: 0, height: 0 } }}
        scopeName={block.name} version={structure.structure_version} checksum={structure.checksum}
        revisionId={revisionId} canManage={canManage} dirty={false} onCreated={revision => {
          setPicked(null);
          setCreated(revision.revision_id);
          onHeadChanged();
        }} />
    </section> : null}
    {created ? <p role="status">Revision created · Unverified. <Link to={designLink(root, designId, "revisions") + `?revision=${created}`}>View Revision</Link></p> : null}
    <div className="row wrap">
      <Link className="button" to={designLink(root, designId, "files")}>Edit the draft files</Link>
      <Link className="button" to={designLink(root, designId, "revisions")}>Restore an earlier revision</Link>
    </div>
  </section>;
}

function LocalCanvasImport({ disabled, onStage }: { disabled: boolean; onStage: (doc: CanvasDoc) => void }) {
  const store = useMemo(() => createDraftStore(), []);
  const action = useAction();
  const [entries, setEntries] = useState<Awaited<ReturnType<typeof store.list>> | null>(null);
  const [chosen, setChosen] = useState("");
  const entry = entries?.find(item => `${item.source}:${item.design}` === chosen);
  function refresh() {
    void action.perform(() => store.list(), value => { setEntries(value); setChosen(""); });
  }
  return <details className="local-draft-import" onToggle={e => {
    if (e.currentTarget.open && entries === null && !action.error && !action.busy) refresh();
  }}>
    <summary>Import local draft</summary>
    <p>Preview a browser-saved diagram. The original local draft stays unchanged.</p>
    <button type="button" className="button small" disabled={disabled || action.busy} onClick={refresh}>Refresh local drafts</button>
    {action.error ? <p role="alert">{String(action.error)}</p> : null}
    {entries?.length === 0 ? <p>No local drafts were found.</p> : null}
    {entries?.length ? <label>Local draft <select value={chosen} disabled={disabled} onChange={e => setChosen(e.target.value)}>
      <option value="">Choose a local draft</option>
      {entries.map(item => <option key={`${item.source}:${item.design}`} value={`${item.source}:${item.design}`} disabled={!item.doc}>
        {item.design} · {item.source}{item.error ? " · unreadable" : ""}
      </option>)}
    </select></label> : null}
    <button type="button" className="button small" disabled={disabled || !entry?.doc} onClick={() => {
      if (entry?.doc) onStage(entry.doc);
    }}>Preview selected diagram</button>
  </details>;
}

function StructureWorkspace({ api, client, scope, ide, root, designId, canvasDesignKey, adviceDesign, canManage, selectedRun, onRunSelected, seed, initialDoc, initialDirty, initialStatus, staged, onConfirmImport, onDiscardImport, onImport, onStageImport, onReload, simulationPanel, synthesisPanel, revisionId, onHeadChanged, legacyPreview = false }: {
  revisionId: string | null;
  onHeadChanged: () => void;
  api?: WorkspaceClient;
  client: EnterpriseClient;
  scope: SpaceRefV3;
  ide: IdeDesignClient;
  root: string;
  designId: string;
  canvasDesignKey: string;
  adviceDesign?: CanvasAdviceDesignId;
  canManage: boolean;
  selectedRun: DesignTimelineRunView | null;
  onRunSelected: (run: DesignTimelineRunView) => void;
  seed: StructureSeed;
  initialDoc: CanvasDoc;
  /** 导入替换会重挂载编辑器，dirty 与提示必须跟着带进来，否则 Save 会被锁死。 */
  initialDirty: boolean;
  initialStatus: string;
  staged: StagedImport | null;
  onConfirmImport: () => void;
  onDiscardImport: () => void;
  onImport: (file: File) => void;
  onStageImport: (doc: CanvasDoc) => void;
  onReload: () => void;
  legacyPreview?: boolean;
  simulationPanel?: ReactNode;
  synthesisPanel?: ReactNode;
}) {
  const t = useT();
  const [dirty, setDirty] = useState(initialDirty);
  const [canvasParams, setCanvasParams] = useSearchParams();
  const requestedRevision = canvasParams.get("rtlRevision");
  const pinnedRtl = requestedRevision && /^[0-9a-f]{32}$/i.test(requestedRevision) ? requestedRevision : null;
  const zh = useI18n().lang === "zh";
  const tf = useTf();
  const [tool, setTool] = useState<CanvasTool>(SELECT_TOOL);
  const [view, setView] = useState<"architecture" | "rtl">(pinnedRtl ? "rtl" : "architecture");
  const [canvasSource, setCanvasSource] = useState<"draft" | "revision" | null>(null);
  const [query, setQuery] = useState("");
  const [palette, setPalette] = useState(false);
  const [status, setStatus] = useState(initialStatus);
  const [acceptImport, setAcceptImport] = useState(false);
  const importFile = useRef<HTMLInputElement>(null);
  const [dockOpen, setDockOpen] = useState(false);
  const [dockTab, setDockTab] = useState<DockTab>("problems");
  const [dockHeight, setDockHeight] = useState(260);
  const [railTab, setRailTab] = useState<"inspector" | "diagnostics">("inspector");
  const [assistantIntent, setAssistantIntent] = useState<AssistantIntent | null>(null);
  const [area, setArea] = useState<CanvasRegion | null>(null);
  const [areaOpen, setAreaOpen] = useState(false);
  const [areaGeneration, setAreaGeneration] = useState(0);
  const [createdRevision, setCreatedRevision] = useState<{ id: string; seq: number } | null>(null);
  const [confirmedHead, setConfirmedHead] = useState<{ id: string; previous: string | null } | null>(null);
  const [savedVersion, setSavedVersion] = useState(seed.version);
  const head = useRef({ etag: seed.etag, version: seed.version, checksum: seed.checksum, semantic: seed.semanticChecksum });
  const action = useAction();
  const readOnly = !canManage || legacyPreview;
  const shell = useCanvasShell();
  const shellRef = useRef<HTMLDivElement | null>(null);
  const fullscreen = useFullscreenWorkspace(shellRef);
  const guard = useUnsavedGuard(dirty, (target) => `Opening ${target} discards the unsaved canvas edits.`);

  const editor = useBlockEditor("fifo", {
    hosted: { initialDoc, onChange: () => { setDirty(true); setAcceptImport(false); setArea(null); setAreaOpen(false); } },
  });
  const architecture = useMemo(() => {
    if (view !== "architecture") return null;
    const projection = architectureScope(editor.doc, editor.scopeId);
    if (!projection) return null;
    const { doc } = projection;
    return {
      ...projection,
      blocks: listBlocks(doc, editor.scopeId),
      nets: listNets(doc, editor.scopeId),
      index: buildSceneIndex(doc, editor.scopeId),
      bounds: blocksBounds(doc, editor.scopeId),
    };
  }, [editor.doc, editor.scopeId, view]);
  const canvasEditor: BlockEditor = architecture ? {
    ...editor,
    doc: architecture.doc,
    blocks: architecture.blocks,
    nets: architecture.nets,
    index: architecture.index,
    selection: {
      blocks: editor.selection.blocks.filter(id => id in architecture.doc.blocks),
      net: editor.selectedNet && architecture.doc.nets[editor.selectedNet.id] ? editor.selectedNet.id : null,
    },
    selectedBlocks: editor.selectedBlocks.filter(block => block.id in architecture.doc.blocks),
    selectedNet: editor.selectedNet ? architecture.doc.nets[editor.selectedNet.id] ?? null : null,
    fitToContent: () => editor.fitToContent(architecture.bounds),
    selectAll: () => editor.setSelection({ blocks: architecture.blocks.map(block => block.id), net: null }),
  } : editor;
  const canvasReadOnly = readOnly || architecture !== null;
  const activeArea = area?.scope === editor.scopeId ? area : null;
  const baseRevision = confirmedHead && revisionId === confirmedHead.previous ? confirmedHead.id : revisionId;
  const diagramRevision = pinnedRtl ?? baseRevision;
  const emptyCanvas = Object.keys(initialDoc.blocks).length === 0;
  const wantsRevision = !legacyPreview && !!diagramRevision
    && (!!pinnedRtl || canvasSource === "revision" || (canvasSource === null && emptyCanvas && !dirty));
  const revisionGraph = useAbortableLoad(async signal => {
    if (!wantsRevision || !diagramRevision || (canvasSource === null && staged)) return null;
    const result = await ide.rtlIndex(designId, diagramRevision, signal);
    if (result.revision_id !== diagramRevision || (result.index && (
      result.index.design_id !== designId || result.index.revision_id !== diagramRevision
    ))) throw new Error("RTL index belongs to a different revision or design.");
    return result;
  }, [wantsRevision, diagramRevision, ide, designId, canvasSource === null && !!staged]);
  const indexed = revisionGraph.data?.index;
  const previewIndex = wantsRevision && !staged && !revisionGraph.error
    && revisionGraph.data?.status === "READY" && indexed?.revision_id === diagramRevision
    && indexed.design_id === designId && moduleAt(indexed, []) ? indexed : null;
  const showingRevision = previewIndex !== null;

  function changeCanvasSource(next: "draft" | "revision"): void {
    if (pinnedRtl) {
      const params = new URLSearchParams(canvasParams);
      for (const key of ["rtlRevision", "rtlScope", "rtlInstance", "rtlSignal"]) params.delete(key);
      setCanvasParams(params, { replace: true });
    }
    setCanvasSource(next);
    setAssistantIntent(null);
    setPalette(false);
    setTool(SELECT_TOOL);
    updateArea(null);
    if (next === "draft") setView("rtl");
  }
  function updateArea(next: CanvasRegion | null): void {
    setArea(next);
    setAreaGeneration(n => n + 1);
    if (!next) setAreaOpen(false);
  }
  function changeView(next: "architecture" | "rtl"): void {
    if (next === view) return;
    setView(next);
    editor.cancelPending();
    editor.setSelection({ blocks: [], net: null });
    setTool(SELECT_TOOL);
    updateArea(null);
  }
  function showArea(): void {
    setAssistantIntent(null);
    setAreaOpen(true);
  }
  function showAssistant(): void {
    setAreaOpen(false);
    setAssistantIntent("explain");
  }
  useEffect(() => {
    setArea(null);
    setAreaOpen(false);
  }, [editor.scopeId]);

  const problems = useMemo(
    () => structureProblems(editor.doc, { designId, extras: seed.extras }),
    [editor.doc, designId, seed.extras],
  );
  const stale = isStale(action.error);
  const configuredBlocks = useMemo(
    () => Object.values(seed.extras).filter((entry) => Object.keys(entry.configuration).length > 0).length,
    [seed.extras],
  );
  const sketchApplyBlockedReason = Object.values(editor.doc.blocks).some((block) => block.parent_id !== null)
    ? "This diagram contains nested scopes. The candidate can be reviewed, but applying it is disabled to preserve the hierarchy."
    : Object.keys(seed.extras).length > 0
      ? "This design has server-side block configuration. Applying a full replacement could drop it, so apply is disabled until configuration-preserving merge is available."
      : undefined;

  function note(message: string): void {
    setStatus(message);
  }

  function save(): void {
    if (readOnly || !dirty || problems.length > 0 || action.busy) return;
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
    { id: "fit", label: "Fit diagram to content", run: () => canvasEditor.fitToContent() },
    { id: "layout", label: "Run auto layout", run: () => { void editor.runLayout(); } },
    { id: "undo", label: "Undo diagram edit", run: () => editor.undo() },
    { id: "redo", label: "Redo diagram edit", run: () => editor.redo() },
    { id: "root", label: "Go to root scope", run: () => editor.setScope(null) },
    { id: "select-all", label: "Select all blocks in this scope", run: () => canvasEditor.selectAll() },
    { id: "export", label: "Export diagram as JSON", run: () => triggerDownload(
      new Blob([editor.exportJson()], { type: "application/json" }), `${designId}-structure.json`) },
  ].filter(command => (!readOnly || command.id !== "save")
    && (!canvasReadOnly || !["layout", "undo", "redo"].includes(command.id))),
  [editor, canvasEditor, designId, readOnly, canvasReadOnly, dirty, problems.length, action.busy]);

  const openDock = (tab: DockTab): void => {
    setDockTab(tab);
    setDockOpen(true);
  };
  const openRail = (tab: "inspector" | "diagnostics"): void => {
    setAssistantIntent(null);
    setAreaOpen(false);
    if (shell.railCollapsed) shell.toggleRail();
    setRailTab(tab);
  };
  const revealSignalTrace = (): void => {
    if (shell.railCollapsed) shell.toggleRail();
    setRailTab("inspector");
  };
  const railTabs = ["inspector", "diagnostics"] as const;

  return <>
    <div className="blocks-page">
      <div className="blocks-toolbar">
        <div className="blocks-toolbar-row">
          <div className="blocks-toolbar-group" role="group" aria-label={t("canvas.abstraction")}>
            <button type="button" className={`button small${view === "architecture" ? " button-primary" : ""}`}
              aria-pressed={view === "architecture"} onClick={() => changeView("architecture")}>{t("canvas.architecture")}</button>
            <button type="button" className={`button small${view === "rtl" ? " button-primary" : ""}`}
              aria-pressed={view === "rtl"} onClick={() => changeView("rtl")}>{showingRevision
                ? (zh ? "模块 RTL" : "Module RTL") : (zh ? "全部结构" : "Full structure")}</button>
            {api ? <Link className="button small" to={designLink(root, designId, "reports")
              + (previewIndex ? `?${new URLSearchParams({ revision: previewIndex.revision_id })}` : "")}
              title={t("canvas.schematicReportsHint")}>{t("canvas.schematicReports")}</Link> : null}
            {diagramRevision ? <Link className="button small" to={rtlRevisionHref(root, designId, diagramRevision)}>
              {t("canvas.rtlIndex")}
            </Link> : null}
            {diagramRevision && !legacyPreview ? <button type="button" className="button small"
              onClick={() => changeCanvasSource(wantsRevision ? "draft" : "revision")}>
              {wantsRevision ? (zh ? "打开结构草稿" : "Open structure draft") : (zh ? "查看版本 RTL" : "View revision RTL")}
            </button> : null}
            {previewIndex ? <span className="muted" title={previewIndex.revision_id}>
              {zh ? "版本 RTL · 只读" : "Revision RTL · read only"} <code>{previewIndex.revision_id.slice(0, 10)}</code>
            </span> : <span className="muted">{zh ? "结构草稿" : "Structure draft"}</span>}
          </div>
          <span className="ws-toolbar-sep" aria-hidden="true" />
          {!showingRevision ? <CanvasToolbar editor={canvasEditor} tool={tool} readOnly={canvasReadOnly} aiLabel={t("rail.ai")}
            onToolChange={next => { updateArea(null); setTool(next); }}
            onAskAi={api ? showAssistant : undefined}
            onAskChanges={api ? () => { setAreaOpen(false); setAssistantIntent("change"); } : undefined}
            onSelectArea={api ? () => { updateArea(null); setAssistantIntent(null); setTool({ mode: "region" }); } : undefined}
            onOpenSelection={activeArea && activeArea.blocks.length + activeArea.nets.length > 0 ? showArea : undefined}
            onCommandPalette={() => setPalette(true)} onImport={() => importFile.current?.click()}
            onExport={() => {
              triggerDownload(new Blob([editor.exportJson()], { type: "application/json" }), `${designId}-structure.json`);
              note("Exported the canvas as a diagram JSON file. The saved draft was not changed.");
            }}
            onClear={() => { editor.clearDiagram(); note("The canvas is empty locally. Save to write an empty structure draft."); }} /> : null}
          <div className="blocks-toolbar-group">
            {/* 全屏状态只认 document.fullscreenElement，浏览器不给 API 时那句提示会记下原因。 */}
            {api ? <>
              <button type="button" className="button small" onClick={() => openDock("simulation")}>Simulation</button>
              <button type="button" className="button small" onClick={() => openDock("synthesis")}>Synthesis</button>
            </> : null}
            <button type="button" className="button small" aria-pressed={fullscreen.active}
              onClick={() => { void fullscreen.toggle().then(note); }}>
              {fullscreen.active ? "Dock the workspace" : "Full screen the workspace"}
            </button>
            <button type="button" className="button small" disabled={!shell.railDirty} onClick={() => {
              shell.resetLayout();
              note("Panel layout reset to the default widths and both panels are open.");
            }}>Reset panel layout</button>
          </div>
          <span className="ws-toolbar-sep" aria-hidden="true" />
          {!showingRevision ? <div className="blocks-toolbar-group">
            <button type="button" className="button small" disabled={action.busy} onClick={() => {
              if (!dirty || window.confirm(t("canvas.discard"))) onReload();
            }}>{t("canvas.reload")}</button>
            <input ref={importFile} hidden type="file" accept=".json,application/json"
              aria-label={t("canvas.importFile")} disabled={readOnly || action.busy}
              onChange={(event) => {
                const chosen = event.currentTarget.files?.[0];
                event.currentTarget.value = "";
                if (chosen) onImport(chosen);
              }} />
            <button type="button" className="button button-primary" onClick={save}
              disabled={readOnly || !dirty || problems.length > 0 || action.busy}>Save structure draft</button>
          </div> : null}
        </div>
        {/* 画布不写本地草稿存储，离开本页就是丢弃全部本地编辑（撤销栈也一起没）。 */}
        <UnsavedChangesDialog guard={guard} />
        {!legacyPreview && !showingRevision ? <LocalCanvasImport disabled={readOnly || action.busy} onStage={onStageImport} /> : null}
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
        {createdRevision ? <p className="blocks-notice" role="status">
          Revision {createdRevision.seq} created · Unverified. <Link to={designLink(root, designId, "revisions") + `?revision=${createdRevision.id}`}>View Revision</Link>
        </p> : null}
        {shell.remembered ? null : <p className="blocks-hint" role="alert">
          The browser refused to store the panel layout, so it will go back to the defaults on reload.
        </p>}
        {wantsRevision && !showingRevision && !staged ? <p className="blocks-hint" role="status">
          {revisionGraph.loading ? (zh ? "正在读取版本 RTL…" : "Loading revision RTL…")
            : (zh ? "此版本的 RTL 图暂不可用，请打开 RTL 结构索引查看状态。" : "The revision diagram is unavailable. Open the RTL index for its status.")}
        </p> : null}
        {emptyCanvas && !showingRevision && !wantsRevision ? <p className="blocks-hint" role="status">
          {seed.presence === "legacy_absent"
            ? "This design has no saved structure yet. Place blocks here and save to create structure draft v1."
            : "The saved structure for this scope is empty. Place blocks and save to fill it in."}
        </p> : null}
      </div>

      <div ref={shellRef} className={`blocks-body canvas-shell${shell.explorerCollapsed ? " canvas-shell-explorer-collapsed" : ""}${shell.railCollapsed ? " canvas-shell-rail-collapsed" : ""}`}
        style={shell.railDirty && !shell.railCollapsed
          ? { "--canvas-rail-now": `${shell.railWidth}px` } as CSSProperties : undefined}>
        {previewIndex ? <>
          <RevisionCanvas key={pinnedRtl ? canvasParams.toString() : previewIndex.revision_id}
            index={previewIndex} includeCells={view === "rtl"}
            focus={pinnedRtl ? { scope: canvasParams.getAll("rtlScope").slice(0, 64),
              instance: canvasParams.get("rtlInstance") ?? undefined,
              signal: canvasParams.get("rtlSignal") ?? undefined } : undefined}
            onEnterScope={(depth) => changeView(depth === 0 ? "architecture" : "rtl")}
            evidenceAccess={api ? { api, scope, root } : undefined}
            filesUrl={designLink(root, designId, "files")} explorerCollapsed={shell.explorerCollapsed}
            railCollapsed={shell.railCollapsed} toggleExplorer={shell.toggleExplorer} toggleRail={shell.toggleRail} />
          {shell.railCollapsed ? null : <RailSplitter width={shell.railWidth} onWidth={shell.setRailWidth} />}
        </> : <>
        <CanvasExplorer editor={canvasEditor} query={query} setQuery={setQuery}
          collapsed={shell.explorerCollapsed} onToggle={shell.toggleExplorer} onSelectSignal={revealSignalTrace} />
        <div className="blocks-stage workspace-draft-diagram">
          {/* Minimap 由 BlockCanvas 内部渲染，这里再放一个会重叠出两个缩略图。 */}
          <BlockCanvas editor={canvasEditor} tool={tool} onToolChange={setTool} readOnly={canvasReadOnly} onAskAi={api ? showAssistant : undefined}
            region={activeArea} onRegion={api ? updateArea : undefined}
            onInspect={() => openRail("inspector")}
            onSelectSignal={revealSignalTrace}
            onCommandPalette={() => setPalette(true)}
            keyboardScope="canvas" />
          {architecture ? <div className="canvas-abstraction-note" role="status">
            {tf("canvas.hiddenPrimitives", { gates: architecture.hiddenBlocks, branches: architecture.hiddenNets })}
            <button type="button" className="button small" onClick={() => changeView("rtl")}>{t("canvas.showInRtl")}</button>
          </div> : null}
          {api && activeArea ? <div className="row wrap rtl-region-bar" style={{ position: "absolute", left: 12, bottom: 12, zIndex: 2 }}>
            {activeArea.blocks.length + activeArea.nets.length > 0 ? <>
              <button className="button small" type="button" onClick={showArea}>Ask AI about this area</button>
              <button className="button small" type="button" onClick={() => updateArea(null)}>Clear area</button>
            </> : <span className="button small" role="status">No blocks or wires in this area.</span>}
          </div> : null}
        </div>
        {shell.railCollapsed ? null : <RailSplitter width={shell.railWidth} onWidth={shell.setRailWidth} />}
        {shell.railCollapsed ? <aside className="blocks-rail blocks-rail-right blocks-rail-collapsed" aria-label="Inspector and diagnostics">
          <button type="button" className="ws-panel-toggle" onClick={shell.toggleRail}
            aria-label="Expand the inspector panel" title="Expand the inspector panel"><PanelRightIcon size={14} /></button>
          {api ? <button type="button" className="ws-tool" onClick={showAssistant}
            aria-label="Open Copilot drawer" title={t("rail.ai")}><SparkleIcon size={14} /></button> : null}
        </aside> : <aside className="blocks-rail blocks-rail-right" aria-label="Inspector and diagnostics">
          <div className="blocks-rail-title-row">
            <div className="blocks-rail-tabs" role="tablist" aria-label="Right panel">
              {railTabs.map((tab, index) => (
                <button key={tab} type="button" role="tab" aria-selected={railTab === tab}
                  tabIndex={railTab === tab ? 0 : -1}
                  className={railTab === tab ? "is-active" : ""}
                  onClick={() => setRailTab(tab)}
                  onKeyDown={(event: KeyboardEvent<HTMLButtonElement>) => {
                    const target = tablistTarget(event.key, index, railTabs.length);
                    if (target === null) return;
                    event.preventDefault();
                    const next = railTabs[target];
                    if (next === undefined) return;
                    setRailTab(next);
                    const buttons = event.currentTarget.parentElement?.querySelectorAll<HTMLButtonElement>('[role="tab"]');
                    buttons?.[target]?.focus();
                  }}>
                  {tab === "inspector" ? <><InfoIcon size={13} /> Inspector</> : "Checks"}
                </button>
              ))}
            </div>
            {api && fullscreen.active ? <button type="button" className="button small"
              onClick={showAssistant}>{t("rail.ai")}</button> : null}
            <button type="button" className="ws-panel-toggle" onClick={shell.toggleRail}
              aria-label="Collapse the inspector panel" title="Collapse the inspector panel"><PanelRightIcon size={14} /></button>
          </div>
          <div className="blocks-rail-content">
            {railTab === "inspector" ? <>
              <BlockInspector editor={canvasEditor} readOnly={canvasReadOnly} />
              {configuredBlocks > 0 ? <p className="blocks-rail-note">
            {configuredBlocks} block(s) carry server-recorded configuration. The canvas keeps it byte-for-byte on save.
              </p> : null}
            </> : null}
            {railTab === "diagnostics" ? <DiagnosticsPanel issues={editor.issues} problems={problems} caveats={seed.caveats} onLocate={(issue) => {
              if (architecture && ((issue.net_id !== undefined && !architecture.doc.nets[issue.net_id])
                || (issue.block_id !== null && !architecture.doc.blocks[issue.block_id]))) changeView("rtl");
              if (issue.net_id !== undefined) {
                editor.setSelection({ blocks: [], net: issue.net_id });
                editor.centerOnNet(issue.net_id);
                return;
              }
              if (issue.block_id !== null) {
                editor.setSelection({ blocks: [issue.block_id], net: null });
                editor.centerOnBlock(issue.block_id);
              }
            }} /> : null}
          </div>
        </aside>}
        {api ? <CanvasAssistantDrawer intent={assistantIntent} onIntent={setAssistantIntent} onCloseRegion={() => setAreaOpen(false)}
          region={areaOpen && activeArea ? <RegionCopilot key={`${areaGeneration}:${savedVersion}:${baseRevision}`}
            ide={ide} designId={designId} region={activeArea}
            scopeName={activeArea.scope ? editor.doc.blocks[activeArea.scope]?.name ?? activeArea.scope : "Root scope"}
            version={savedVersion} checksum={head.current.checksum} revisionId={baseRevision} canManage={canManage} dirty={dirty}
            onCreated={revision => {
              setConfirmedHead({ id: revision.revision_id, previous: revision.parent_revision_id });
              setCreatedRevision({ id: revision.revision_id, seq: revision.seq });
              updateArea(null);
              onHeadChanged();
            }} /> : undefined}
          review={{
            editor, design: adviceDesign, requestAdvice: api.canvasAdvice,
            implementationUrl: designLink(root, designId, "implementation") + "?copilot=1",
            requestRunAdvice: (runId, request) => api.canvasRunAdvice(designId, runId, request),
            runContext: selectedRun ? {
              runId: selectedRun.run_id, revisionId: selectedRun.design_revision_id, flow: selectedRun.flow,
              state: selectedRun.state, resultAvailable: selectedRun.result_available,
            } : null,
          }}
          changes={{
            api, designId, canvasDesignKey,
            existingBlockIds: [...Object.keys(editor.doc.blocks), ...Object.keys(seed.extras)],
            currentBlocks: editor.blocks, currentNets: editor.nets,
            applyBlockedReason: sketchApplyBlockedReason, disabled: readOnly,
            onApply: (candidate) => {
              editor.replaceDiagram(candidate, "ai-candidate", "AI proposal applied locally. Review it, then save the structure draft explicitly.");
              setDirty(true);
              setAcceptImport(false);
              note("AI proposal applied locally. The saved structure draft is unchanged until you save.");
            },
          }} /> : null}
        </>}
      </div>

      <WorkspaceDock editor={editor} open={dockOpen} tab={dockTab} height={dockHeight}
        onTab={openDock} onClose={() => setDockOpen(false)} onHeightChange={setDockHeight}
        generationContent={legacyPreview ? undefined : <div className="stack ai-design-dock-content">
          <GenerationPanel ide={ide} designId={designId} canManage={canManage} savedVersion={savedVersion} />
        </div>}
        historyContent={api ? <DesignRunHistoryDock api={api} client={client} scope={scope} root={root} designId={designId}
          onSelectRun={onRunSelected} onOpenFlow={openDock} /> : undefined}
        simulationContent={simulationPanel ? <>
          {selectedRun ? <p className="notice">Selected run {selectedRun.run_id}; the verification form is pinned to revision {selectedRun.design_revision_id}.</p> : null}
          {dirty ? <p className="notice notice-warn">The canvas has unsaved edits. Save first; simulation runs use a committed revision.</p> : null}
          {simulationPanel}
        </> : undefined}
        synthesisContent={synthesisPanel ? <>
          {selectedRun ? <p className="notice">Selected run {selectedRun.run_id}; the physical design form is pinned to revision {selectedRun.design_revision_id}.</p> : null}
          {dirty ? <p className="notice notice-warn">The canvas has unsaved edits. Save first; synthesis uses a committed design revision.</p> : null}
          {synthesisPanel}
        </> : undefined} />

      <WorkspaceStatusBar>
        <StatusBarGroup>
          {showingRevision ? <span>{Object.keys(previewIndex.modules).length} {zh ? "个模块定义" : "module definitions"}</span> : <>
          <span>{editor.blocks.length} {t("status.blocks")} · {editor.nets.length} {t("status.nets")} {t("status.inScope")}</span>
          <span className="ws-status-sep" aria-hidden="true" />
          <span>{readOnly ? "Your role can read this structure but cannot save it."
            : dirty ? "Unsaved local edits" : `Saved through v${head.current.version}.`}</span>
          {problems.length > 0 ? <span className="badge badge-bad">{problems.length} blocking issue(s)</span> : null}
          </>}
        </StatusBarGroup>
        <StatusBarGroup align="end">
          {!showingRevision ? <><span className="ws-status-mono" aria-label={t("status.zoom")}>{editor.zoomPercent}%</span>
          <span className="ws-status-sep" aria-hidden="true" />
          <span className="ws-status-mono">structure v{head.current.version}</span>
          <span className="ws-status-sep" aria-hidden="true" />
          <span className="ws-status-mono">semantic {head.current.semantic.slice(0, 18)}…</span>
          <span className="ws-status-sep" aria-hidden="true" />
          </> : null}
          <Link to={designLink(root, designId, "overview")}>← Design overview</Link>
        </StatusBarGroup>
      </WorkspaceStatusBar>
    </div>

    {palette ? <CommandPalette commands={commands} onClose={() => setPalette(false)} /> : null}
    {stale ? <p role="alert" className="inline-error">
      The structure draft changed since it was read ({action.error instanceof ApiError ? action.error.status : "conflict"}).
      Reload from server and retry; your local edits were not written.
    </p> : null}
    <CapabilityNotice error={action.error} capability="Structure save" />
  </>;
}

export function DesignCanvasPage({ api, client, scope, ide, root, canManage, designId, canvasDesignKey, adviceDesign, simulationPanel, synthesisPanel, selectedRun, onRunSelected }: {
  api?: WorkspaceClient;
  client: EnterpriseClient;
  scope: SpaceRefV3;
  ide: IdeDesignClient;
  root: string;
  canManage: boolean;
  designId: string;
  canvasDesignKey?: string;
  adviceDesign?: CanvasAdviceDesignId;
  simulationPanel?: ReactNode;
  synthesisPanel?: ReactNode;
  selectedRun: DesignTimelineRunView | null;
  onRunSelected: (run: DesignTimelineRunView) => void;
}) {
  const t = useT();
  const [epoch, setEpoch] = useState(0);
  const [staged, setStaged] = useState<StagedImport | null>(null);
  const [applied, setApplied] = useState<{ doc: CanvasDoc; token: number; note: string } | null>(null);
  const [importNote, setImportNote] = useState("");
  const upgrade = useAction();
  const [confirmUpgrade, setConfirmUpgrade] = useState(false);
  const loaded = useAbortableLoad(async signal => {
    const design = (await ide.design(designId, signal)).body;
    if (design.design_id !== designId) throw new Error("Design response does not match this URL.");
    if (design.draft_authority === "assets") {
      return { design, structure: await ide.structureDraft(designId, signal), preview: null, previewError: null };
    }
    if (design.draft_authority === "legacy") {
      try {
        return { design, structure: null, preview: await ide.legacyCanvasPreview(designId, signal), previewError: null };
      } catch (cause) {
        if (signal.aborted) throw cause;
        return { design, structure: null, preview: null, previewError: cause };
      }
    }
    throw new Error("Unknown draft authority. No canvas or draft was opened.");
  }, [ide, designId]);
  const design = loaded.data?.design;
  const legacyPreview = design?.draft_authority === "legacy";
  const resolvedCanvasDesignKey = canvasDesignKey ?? design?.design_key ?? designId;
  const resolvedAdvice = adviceDesign ?? (REGISTERED_ADVICE.has(resolvedCanvasDesignKey)
    ? resolvedCanvasDesignKey as CanvasAdviceDesignId : undefined);
  const structure = loaded.data?.structure?.body ?? null;
  const preview = loaded.data?.preview ?? null;
  const document = structure?.draft ?? preview?.draft ?? null;
  const wrongDesign = document !== null && ((structure ?? preview)?.design_id !== designId || document.design_id !== designId);

  const parsed = useMemo(
    () => document && !wrongDesign ? readStructure(document, { design: designId }) : null,
    [document, designId, wrongDesign],
  );
  const unsupported = parsed?.unsupported ?? [];

  const seed = useMemo<StructureSeed | null>(() => {
    if ((!structure && !preview) || parsed === null || parsed.doc === null || unsupported.length > 0) return null;
    return {
      doc: parsed.doc,
      etag: loaded.data?.structure?.etag ?? null,
      version: structure?.structure_version ?? preview!.legacy.version,
      checksum: structure?.checksum ?? preview!.legacy.checksum,
      semanticChecksum: structure?.semantic_checksum ?? "",
      presence: parsed.document.presence,
      extras: parsed.extras,
      caveats: parsed.caveats,
    };
  }, [structure, preview, parsed, unsupported.length, loaded.data]);

  const fallbackStructure = structure ?? (preview ? {
    draft: preview.draft, structure_version: preview.legacy.version, checksum: preview.legacy.checksum, semantic_checksum: "",
  } : null);
  const initialDoc = applied?.doc ?? seed?.doc ?? null;
  /**
   * key 里必须带上服务端读数的身份：`reload()` 只把 epoch 加一，而点击那一轮渲染里 seed
   * 还是**上一次**的读数（页内 Save 不会刷新 loaded.data），编辑器于是按旧草稿重新播种；
   * 等新读数到达时 key 已经不再变化，画布就永远停在旧内容上。浏览器里实测命中过——
   * 保存到 v1 后点 Reload，顶部提示已是 v1，画布却是 v0 的空草稿。
   * version 是服务端单调递增的草稿号，checksum 是草稿内容摘要，两者一起构成「该不该重新播种」。
   */
  const editorEpoch = `${designId}:${design?.draft_authority}:${epoch}:${applied?.token ?? 0}:${seed ? `${seed.version}:${seed.checksum}` : "pending"}`;

  function reload(): void {
    setConfirmUpgrade(false);
    setImportNote("");
    setStaged(null);
    setApplied(null);
    // epoch 仍然要加：服务端内容没变、但本地有未保存编辑时，只有换 key 才能兑现
    // 「Reload 会丢弃本地改动」这句话。
    setEpoch((value) => value + 1);
    loaded.refresh();
  }

  function stageDiagram(doc: CanvasDoc): void {
    if (!seed || !canManage || legacyPreview) return;
    // 替换本地图可能丢弃未出现在候选中的服务端块配置，应用前显示确数。
    const dropped = Object.entries(seed.extras).filter(([id, extra]) =>
      doc.blocks[id] === undefined && Object.keys(extra.configuration).length > 0).length;
    setImportNote("");
    setStaged({ doc: { ...doc, design: designId }, dropped });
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
        stageDiagram(doc);
      } catch {
        setImportNote("That file is not valid JSON. Nothing was changed.");
      }
    };
    reader.readAsText(file);
  }

  function applyUpgrade(): void {
    if (!preview || !parsed || !confirmUpgrade || loaded.loading || upgrade.busy || !canManage || design?.status !== "active") return;
    void upgrade.perform(async () => {
      const result = await ide.upgradeLegacyCanvas(designId, preview.legacy);
      if (result.design_id !== designId || result.draft_authority !== "assets") throw new Error("Unexpected upgrade response.");
      return result;
    }, reload, () => setConfirmUpgrade(false));
  }

  return <DesignShell root={root} designId={designId} current="canvas"
    eyebrow="RTL structure" title={design?.display_name || design?.design_key || "Structure canvas"}
    description="Blocks and connections saved as this design’s versioned structure draft."
    context={structure ? <>structure draft v{structure.structure_version} · semantic{" "}
      <code>{structure.semantic_checksum?.slice(0, 18)}…</code></> : preview ? <>legacy draft v{preview.legacy.version} · Read-only preview</> : undefined}>

    <CapabilityNotice error={loaded.error} onRetry={loaded.refresh} capability="Structure draft" />
    {loaded.loading && !loaded.data ? <p role="status">Loading the structure draft…</p> : null}
    {importNote !== "" ? <p role="alert" className="inline-error">{importNote}</p> : null}
    {!canManage ? <p role="status">Your role can view this structure but every write entry is disabled.</p> : null}
    {legacyPreview ? <section className="panel stack" aria-label="Legacy canvas upgrade">
      <strong>Legacy structure · Read-only preview</strong>
      <p>To edit with the unified canvas, ask an asset administrator to upgrade this design. Its original draft, revisions and runs are retained.</p>
      <CapabilityNotice error={loaded.data?.previewError ?? upgrade.error} onRetry={reload} capability="Legacy structure preview" />
      {preview && parsed && canManage && design.status === "active" ? <>
        <label><input type="checkbox" checked={confirmUpgrade} disabled={loaded.loading || upgrade.busy}
          onChange={e => setConfirmUpgrade(e.target.checked)} /> Confirm upgrade of this saved draft</label>
        <button type="button" className="button button-primary" onClick={applyUpgrade}
          disabled={!confirmUpgrade || loaded.loading || upgrade.busy}>Upgrade this design</button>
      </> : null}
      <Link to={designLink(root, designId, "revisions")}>View revision history</Link>
    </section> : null}
    {document && parsed === null && !loaded.loading && !loaded.error ? <div className="row wrap inline-error" role="alert">
      <span>{t(wrongDesign ? "canvas.wrongDesign" : document.schema !== STRUCTURE_SCHEMA
        ? "canvas.badSchema" : "canvas.badData")}</span>
      <button type="button" className="button small" onClick={reload}>{t("canvas.reload")}</button>
      <button type="button" className="button small" onClick={() => window.location.reload()}>{t("canvas.refreshPage")}</button>
    </div> : null}
    {fallbackStructure && parsed !== null && unsupported.length > 0 ? <ReadOnlyStructure
      key={`${designId}:${fallbackStructure.checksum}`} root={root} designId={designId} structure={fallbackStructure} unsupported={unsupported}
      ide={api && !legacyPreview ? ide : undefined} revisionId={design?.head_revision_id ?? null}
      canManage={canManage && design?.status === "active"} onHeadChanged={loaded.refresh} /> : null}
    {seed !== null && initialDoc !== null ? <StructureWorkspace key={editorEpoch} api={legacyPreview ? undefined : api} client={client}
      scope={scope} ide={ide} root={root} designId={designId} legacyPreview={legacyPreview}
      canvasDesignKey={resolvedCanvasDesignKey} adviceDesign={resolvedAdvice}
      selectedRun={selectedRun} onRunSelected={onRunSelected}
      canManage={canManage && design?.status === "active"} seed={seed} initialDoc={initialDoc}
      revisionId={design?.head_revision_id ?? null} onHeadChanged={loaded.refresh}
      simulationPanel={legacyPreview ? undefined : simulationPanel} synthesisPanel={legacyPreview ? undefined : synthesisPanel}
      initialDirty={applied !== null} initialStatus={applied?.note ?? ""} staged={staged}
      onImport={stageImport} onStageImport={stageDiagram} onReload={reload}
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
