import { useEffect, useMemo, useState, type FormEvent } from "react";
import { Link, Navigate, Route, Routes, useLocation, useNavigate, useParams, useSearchParams } from "react-router-dom";

import { ApiError } from "../api/shared";
import type { CanvasAdvice, CanvasAdviceRequest } from "../api/canvasAdvice";
import { createEnterpriseClient, type EnterpriseClient, type ResourceRequestV3, type SpaceRefV3 } from "../api/enterprise";
import type { IdeDesignClient } from "../api/ideDesigns";
import { bindIdeVerification, type IdeVerificationClient } from "../api/ideVerification";
import { ACTIVE_RUNS, type DesignDetail, type DesignDraft, type DiagramGeneration, type LogicalRunView, type RunSubmission, type WorkspaceClient } from "../api/workspace";
import { GenerateRtlPanel } from "../components/GenerateRtlPanel";
import { CapabilityNotice } from "../components/CapabilityNotice";
import { RunTable } from "../components/runs/RunTable";
import { MigrationNotice } from "../components/MigrationNotice";
import { DesignInspector } from "../components/design/DesignInspector";
import { DesignRunsPanel } from "../components/design/DesignRunsPanel";
import { DesignWorkspace } from "../components/design/DesignWorkspace";
import { FileTree } from "../components/design/FileTree";
import { ProblemsPanel } from "../components/design/ProblemsPanel";
import { RevisionHistory } from "../components/design/RevisionHistory";
import { RtlEditor } from "../components/design/RtlEditor";
import { ReportView } from "../components/reports/ReportView";
import { ReportsList } from "../components/reports/ReportsList";
import { RunActivity } from "../components/reports/RunActivity";
import { AgentRepairPanel } from "../components/reports/AgentRepairPanel";
import { WaveformPage } from "./WaveformPage";
import { VerificationTaskPanel } from "../components/VerificationTaskPanel";
import { BlockCanvas } from "../components/blockdiagram/BlockCanvas";
import { AiAssistant } from "../components/blockdiagram/AiAssistant";
import { BlockInspector } from "../components/blockdiagram/BlockInspector";
import { DESIGN_IDS, useBlockEditor } from "../components/blockdiagram/useBlockEditor";
import { useAbortableLoad } from "../hooks/useAbortableLoad";
import { useAction } from "../hooks/useAction";
import { useOperationKey } from "../hooks/useOperationKey";
import { useEnterpriseSession } from "../hooks/useEnterpriseSession";
import { DesignFilesPage } from "./DesignFilesPage";
import { DesignOverviewPage } from "./DesignOverviewPage";
import { DesignRevisionsPage } from "./DesignRevisionsPage";
import { DesignReportsPage, DesignRunsPage } from "./DesignRunsPage";
import { DesignTasksPage, DesignTaskDetailPage } from "./DesignTasksPage";
import { DesignVerifyPage } from "./DesignVerifyPage";
import { DesignWorkflowPage } from "./DesignWorkflowPage";
import { DesignsPage } from "./DesignsPage";
import { createDraftStore, type DraftStore } from "../lib/blockdiagram/drafts";
import { DesignCanvasPage } from "./DesignCanvasPage";
import { ImplementationCanvasPage } from "./ImplementationCanvasPage";
import { docFromLegacy, parseDoc } from "../lib/blockdiagram/doc";
import { placeTool, SELECT_TOOL, type CanvasTool } from "../lib/blockdiagram/tools";
import type { CanvasDoc } from "../lib/blockdiagram/types";
import { triggerDownload } from "../lib/download";
import { MODULE_LIBRARY } from "../lib/rtlDesign";
// 路径构造放在 lib 里：侧栏在 `/workspaces/*` 之外也要用同一套规则，
// 这里再导出一次保持既有引用不变。
import { rememberDesign, rememberWorkspace, workspaceHref } from "../lib/workspaceLink";
export { workspaceHref };

function Notice({ error }: { error: unknown }) {
  if (!error) return null;
  const message = error instanceof ApiError
    ? `${error.code || "REQUEST_FAILED"} (${error.status})`
    : error instanceof Error ? error.message : "Request failed.";
  return <p role="alert" className="inline-error">{message}</p>;
}

const sameOrigin = () => createEnterpriseClient();

export function WorkspaceLanding({ client: supplied }: { client?: EnterpriseClient }) {
  const client = useMemo(() => supplied ?? sameOrigin(), [supplied]);
  const session = useEnterpriseSession(client);
  return <main className="content stack">
    <h1>ChipDesign workspaces</h1>
    {session.needsLogin ? <button type="button" className="button button-primary" onClick={() => session.login()}>Sign in</button> : <Notice error={session.error} />}
    {session.loading ? <p>Loading session…</p> : null}
    <ul className="plain-list">{session.spaces.map((space) => space.project && space.workspace ? (
      <li key={`${space.tenant}/${space.project}/${space.workspace}`}><Link to={workspaceHref({
        tenant: space.tenant, project: space.project, workspace: space.workspace,
      })}>{space.tenant_name} / {space.project_name} / {space.workspace_name}</Link> · {space.role}</li>
    ) : null)}</ul>
  </main>;
}

export function WorkspaceFlow({ client: supplied }: { client?: EnterpriseClient }) {
  const { tenant = "", project = "", workspace = "" } = useParams();
  const scope = useMemo(() => ({ tenant, project, workspace }), [tenant, project, workspace]);
  const root = workspaceHref(scope);
  const client = useMemo(() => supplied ?? sameOrigin(), [supplied]);
  const api = useMemo(() => client.workspace(scope), [client, scope]);
  const ide = useMemo(() => client.ide(scope), [client, scope]);
  // 验证侧 IDE 契约复用同一个已配好会话/CSRF/401 的传输层：不能在这里再写一套认证。
  const vf = useMemo(() => bindIdeVerification(ide.request, scope), [ide, scope]);
  // 侧栏在 `/workspaces/*` 之外只能靠这份记忆找到「当前空间」，进到任一空间就刷新它。
  useEffect(() => { rememberWorkspace(scope); }, [scope]);
  const session = useEnterpriseSession(client);
  const membership = session.spaces.find((space) =>
    space.tenant === tenant && space.project === project && space.workspace === workspace);
  const allowed = !session.error && membership !== undefined;
  const canManage = membership?.role !== "viewer";
  if (session.needsLogin) return <main className="content"><h1>Sign in to your workspace</h1>
    <button type="button" className="button button-primary" onClick={() => session.login()}>Sign in</button></main>;
  if (session.loading && !allowed) return <main className="content">Loading session…</main>;
  if (!allowed) return <main className="content"><h1>Workspace access unavailable</h1><Notice error={session.error} />
    <Link to="/projects">Choose a workspace</Link></main>;
  return <div className="stack" key={root}>
    <nav aria-label="Workspace breadcrumb" className="row wrap workspace-breadcrumb">
      <span className="muted">{tenant} / {project} / {workspace}</span>
    </nav>
    <Routes>
      <Route index element={<Navigate to="designs" replace />} />
      <Route path="overview" element={<Overview api={api} root={root} />} />
      <Route path="designs" element={<DesignsPage ide={ide} root={root} canManage={canManage} />} />
      <Route path="designs/:designId/overview" element={<DesignOverviewRoute ide={ide} root={root} canManage={canManage} />} />
      <Route path="designs/:designId/revisions" element={<DesignRevisionsRoute ide={ide} root={root} canManage={canManage} />} />
      <Route path="designs/:designId/files" element={<DesignFilesRoute ide={ide} root={root} canManage={canManage} />} />
      <Route path="designs/:designId/canvas" element={<CanvasRoute api={api} ide={ide} root={root} canManage={canManage} />} />
      <Route path="designs/:designId/tasks" element={<DesignTasksRoute api={api} root={root} canManage={canManage} />} />
      <Route path="designs/:designId/tasks/:taskId" element={<DesignTaskDetailRoute api={api} root={root} canManage={canManage} />} />
      <Route path="designs/:designId/tasks/:taskId/workflow" element={<DesignWorkflowRoute api={api} ide={ide} vf={vf} root={root} canManage={canManage} />} />
      <Route path="designs/:designId/tasks/:taskId/verify" element={<DesignVerifyRoute api={api} ide={ide} vf={vf} root={root} canManage={canManage} />} />
      <Route path="designs/:designId/runs" element={<DesignRunsRoute api={api} root={root} />} />
      <Route path="designs/:designId/reports" element={<DesignReportsRoute api={api} root={root} />} />
      <Route path="designs/:designId/run" element={<VerifyRedirect />} />
      <Route path="designs/:designId/verify" element={<NewRunRoute api={api} root={root} canManage={canManage} />} />
      <Route path="designs/:designId/implementation" element={<ImplementationRoute api={api} ide={ide} root={root} canManage={canManage} />} />
      <Route path="runs" element={<Runs api={api} root={root} />} />
      <Route path="runs/:runId" element={<RunRoute api={api} client={client} scope={scope} root={root} canManage={canManage} />} />
      <Route path="runs/:runId/waveforms/:stageId/:artifactName" element={<WaveformPage api={api} scope={scope} root={root} />} />
      <Route path="legacy-runs/:legacyRunId" element={<MigrationNotice path="Historical run" />} />
      <Route path="results" element={<Navigate to="../reports" replace />} />
      <Route path="reports" element={<Reports api={api} root={root} />} />
      <Route path="reports/:runId" element={<RunRoute api={api} client={client} scope={scope} root={root} canManage={canManage} report />} />
      <Route path="*" element={<h1>Workspace page not found</h1>} />
    </Routes>
  </div>;
}

type PageProps = { api: WorkspaceClient; root: string; canManage?: boolean };

function VerifyRedirect() {
  const location = useLocation();
  const { tenant = "", project = "", workspace = "", designId = "" } = useParams();
  const suffix = `${location.search}${location.hash}`;
  const root = workspaceHref({ tenant, project, workspace });
  return <Navigate to={`${root}/designs/${encodeURIComponent(designId)}/verify${suffix}`} replace />;
}

function RunList({ root, items }: { root: string; items: readonly LogicalRunView[] }) {
  if (!items.length) return <p>No runs.</p>;
  return <ul className="plain-list">{items.map((run) => <li key={run.run_id}>
    <Link to={`${root}/runs/${run.run_id}`}>{run.run_id}</Link> · {run.state} · {run.workflow_id}@{run.workflow_version}
    {run.verification_plan_version ? ` · Plan v${run.verification_plan_version}` : ""}
  </li>)}</ul>;
}

function Overview({ api, root }: PageProps) {
  const data = useAbortableLoad(api.overview, [api]);
  return <section className="stack"><h1>Workspace overview</h1><Notice error={data.error} />
    {!data.error && data.data ? <>
      <p>{data.data.designs} designs · {data.data.revisions} revisions · {data.data.runs} runs · {data.data.active_runs} active</p>
      <p>Confirmed {data.data.confirmed_passed} passed / {data.data.confirmed_failed} failed · Success rate {data.data.success_rate == null ? "not available" : new Intl.NumberFormat("en", { style: "percent", maximumFractionDigits: 1 }).format(data.data.success_rate)}</p>
      <h2>In progress</h2><RunList root={root} items={data.data.in_progress} />
      <h2>Recent failures</h2><RunList root={root} items={data.data.recent_failures} />
      <h2>Published results</h2><RunList root={root} items={data.data.recent_results} />
    </> : null}
  </section>;
}

function DesignOverviewRoute({ ide, root, canManage }: { ide: IdeDesignClient; root: string; canManage: boolean }) {
  const { designId = "" } = useParams();
  return <DesignOverviewPage key={designId} ide={ide} root={root} canManage={canManage} designId={designId} />;
}

function DesignRevisionsRoute({ ide, root, canManage }: { ide: IdeDesignClient; root: string; canManage: boolean }) {
  const { designId = "" } = useParams();
  return <DesignRevisionsPage key={designId} ide={ide} root={root} canManage={canManage} designId={designId} />;
}

function DesignFilesRoute({ ide, root, canManage }: { ide: IdeDesignClient; root: string; canManage: boolean }) {
  const { designId = "" } = useParams();
  return <DesignFilesPage key={designId} ide={ide} root={root} canManage={canManage} designId={designId} />;
}

function initialDraft(design: DesignDetail): DesignDraft {
  const filename = `${design.top_module}.sv`;
  // 验证包决定执行时加载的测试契约，默认必须是已登记包 legacy；design_key 只是设计标识。
  return { schema: 3, design_id: design.design_id, base_revision_id: design.head_revision_id,
    top_module: design.top_module, entry_file: filename, files: [{ path: filename, role: "source", text: "" }],
    include_dirs: ["."], parameters: {}, design_configuration: { verification_package: "legacy" } };
}

function DesignTasksRoute({ api, root, canManage = false }: PageProps) {
  const { designId = "" } = useParams();
  return <DesignTasksPage key={designId} api={api} root={root} canManage={canManage} designId={designId} />;
}

function DesignTaskDetailRoute({ api, root, canManage = false }: PageProps) {
  const { designId = "", taskId = "" } = useParams();
  return <DesignTaskDetailPage key={`${designId}:${taskId}`} api={api} root={root} canManage={canManage}
    designId={designId} taskId={taskId} />;
}

type VerifyPageProps = PageProps & { ide: IdeDesignClient; vf: IdeVerificationClient };

function DesignWorkflowRoute({ api, ide, vf, root, canManage = false }: VerifyPageProps) {
  const { designId = "", taskId = "" } = useParams();
  // key 绑定 task：切 Task 必须重挂画布，否则上一张图会留在新 Task 的草稿位上。
  return <DesignWorkflowPage key={`${designId}:${taskId}`} vf={vf} api={api} ide={ide} root={root}
    designId={designId} taskId={taskId} canManage={canManage} />;
}

function DesignVerifyRoute({ api, ide, vf, root, canManage = false }: VerifyPageProps) {
  const { designId = "", taskId = "" } = useParams();
  return <DesignVerifyPage key={`${designId}:${taskId}`} vf={vf} api={api} ide={ide} root={root}
    designId={designId} taskId={taskId} canManage={canManage} />;
}

function DesignRunsRoute({ api, root }: PageProps) {
  const { designId = "" } = useParams();
  return <DesignRunsPage key={designId} api={api} root={root} designId={designId} />;
}

function DesignReportsRoute({ api, root }: PageProps) {
  const { designId = "" } = useParams();
  return <DesignReportsPage key={designId} api={api} root={root} designId={designId} />;
}

/**
 * Implementation Canvas 必须经由本包装组件取 `designId`：`useParams()` 只能读到
 * **它自己所在路由**的参数，写在 `<Route element={...}>` 的 JSX 里会在父组件
 * （WorkspaceFlow）渲染期求值，拿到的是父路由参数（designId 为 undefined），
 * 面板会因此去请求 `designs/undefined/revisions` 并被 422 挡住。
 */
function ImplementationRoute({ api, ide, root, canManage = false }: PageProps & { ide: IdeDesignClient }) {
  const { designId = "" } = useParams();
  return <ImplementationCanvasPage key={designId} api={api} ide={ide} root={root} canManage={canManage}
    designId={designId} />;
}

/**
 * 旧 `?tab=` 外壳：legacy 草稿编辑器里的 Revisions / Verification / Runs 三个面板已经有
 * 对应的一级页面，但 legacy RevisionHistory 走的是 `/restore-commit`，与新 Revisions 页的
 * restore-preview 不是同一条链路。在 legacy 画布退役前不得强行 redirect，
 * 否则那段行为（确认式恢复）在 UI 里无路可走。现在只保证新建的深链走合法页面。
 */
function CanvasRoute(props: PageProps & { ide: IdeDesignClient }) {
  const { api, ide, root, canManage = false } = props;
  const { tenant = "", project = "", workspace = "", designId = "" } = useParams();
  const [query] = useSearchParams();
  const taskId = query.get("task");
  const planId = query.get("plan");
  // 记下最近打开的画布：侧栏的 Canvas 入口据此直达，而不是每次都从设计列表点进来。
  useEffect(() => {
    rememberDesign({ tenant, project, workspace }, designId);
  }, [tenant, project, workspace, designId]);
  return <DesignCanvasEntry api={api} ide={ide} root={root} canManage={canManage} id={designId}
    requestedTask={taskId} requestedPlan={planId} />;
}

/**
 * `draft_authority` 只在 IDE v1 契约的设计详情里给出，legacy 详情没有这个字段，
 * 所以这里必须按 IDE Accept 头多读一次才能决定画布写哪套草稿存储。
 * 两套入口共用同一个 URL：读不到 authority 时不得猜一个编辑器上去。
 */
function DesignCanvasEntry({ api, ide, root, canManage, id, requestedTask, requestedPlan }: {
  api: WorkspaceClient; ide: IdeDesignClient; root: string; canManage: boolean; id: string;
  requestedTask: string | null; requestedPlan: string | null;
}) {
  const authority = useAbortableLoad((signal) => ide.design(id, signal), [ide, id]);
  if (authority.error) return <Notice error={authority.error} />;
  if (!authority.data) return <p role="status">Loading the draft authority…</p>;
  if (authority.data.body.draft_authority === "assets") {
    return <DesignCanvasPage key={id} ide={ide} root={root} canManage={canManage} designId={id} />;
  }
  return <DesignCanvas key={id} api={api} root={root} canManage={canManage} id={id}
    requestedTask={requestedTask} requestedPlan={requestedPlan} />;
}

function DesignCanvas({ api, root, canManage, id, requestedTask, requestedPlan }: PageProps & { id: string; requestedTask: string | null; requestedPlan: string | null }) {
  const loaded = useAbortableLoad((signal) => Promise.all([api.design(id, signal), api.draft(id, signal)]), [api, id]);
  if (loaded.error) return <Notice error={loaded.error} />;
  if (!loaded.data) return <p>Loading server draft…</p>;
  const [design, draft] = loaded.data;
  return <DraftEditor api={api} root={root} canManage={canManage} design={design} initial={draft.draft} version={draft.version}
    requestedTask={requestedTask} requestedPlan={requestedPlan} />;
}

function DraftDiagram({ designKey, diagram, onChange, disabled, onImport, requestAdvice }: {
  designKey: string;
  diagram: DesignDraft["diagram"];
  onChange: (doc: CanvasDoc) => void;
  disabled: boolean;
  onImport: (file: File) => void;
  requestAdvice: (request: CanvasAdviceRequest) => Promise<CanvasAdvice>;
}) {
  const [tool, setTool] = useState<CanvasTool>(SELECT_TOOL);
  const [starting] = useState(() => {
    const parsed = parseDoc(diagram);
    const matches = parsed?.design === designKey;
    return {
      doc: matches ? parsed : docFromLegacy({ schema: 1, design: designKey, modules: [], nets: [] }),
      invalid: diagram != null && !matches,
    };
  });
  const [replaceInvalid, setReplaceInvalid] = useState(false);
  const editor = useBlockEditor(DESIGN_IDS.find((id) => id === designKey) ?? "fifo", {
    hosted: { initialDoc: starting.doc, onChange },
  });
  const [placement, setPlacement] = useState(MODULE_LIBRARY[0]!.kind);
  return <fieldset disabled={disabled} className="panel stack">
    <legend>Block diagram</legend>
    <p>Saved with the server draft. The diagram itself never enters a revision snapshot; it can seed a candidate RTL generation below.</p>
    <div className="row wrap">
      <label>Replace diagram from JSON <input type="file" accept=".json,application/json" onChange={(e) => {
        const selected = e.currentTarget.files?.[0];
        e.currentTarget.value = "";
        if (selected) onImport(selected);
      }} /></label>
      {starting.invalid && !replaceInvalid ? <button type="button" onClick={() => {
        setReplaceInvalid(true); onChange(starting.doc);
      }}>Replace invalid diagram with empty diagram</button> : null}
    </div>
    {starting.invalid && !replaceInvalid ? <p role="alert">The saved diagram could not be opened. It will be kept until you replace it.</p> : <>
      <div className="row wrap">
        <button type="button" onClick={() => setTool(SELECT_TOOL)}>Select tool</button>
        <label>Block type <select value={placement} onChange={(e) => {
          const choice = MODULE_LIBRARY.find((entry) => entry.kind === e.target.value);
          if (choice) setPlacement(choice.kind);
        }}>{MODULE_LIBRARY.map((entry) => <option key={entry.kind} value={entry.kind}>{entry.label}</option>)}</select></label>
        <button type="button" aria-pressed={tool.mode === "place" && tool.kind === placement} onClick={() => setTool(placeTool(placement))}>Place block</button>
        <button type="button" aria-pressed={tool.mode === "place" && tool.kind === "io" && tool.io === "input"} onClick={() => setTool(placeTool("io", "input"))}>Place input pin</button>
        <button type="button" aria-pressed={tool.mode === "place" && tool.kind === "io" && tool.io === "output"} onClick={() => setTool(placeTool("io", "output"))}>Place output pin</button>
        <button type="button" disabled={!editor.canUndo} onClick={editor.undo}>Undo diagram edit</button>
        <button type="button" disabled={!editor.canRedo} onClick={editor.redo}>Redo diagram edit</button>
        <button type="button" onClick={editor.fitToContent}>Fit diagram</button>
        <button type="button" onClick={() => triggerDownload(new Blob([editor.exportJson()], { type: "application/json" }),
          `${designKey}-diagram.json`)}>Export diagram JSON</button>
      </div>
      <div className="blocks-stage workspace-draft-diagram" ref={(node) => { node?.toggleAttribute("inert", disabled); }}>
        <BlockCanvas editor={editor} tool={tool} onToolChange={setTool} keyboardScope="canvas" />
      </div>
      <p>{editor.blocks.length} blocks · {editor.nets.length} connections in this view</p>
      {editor.notice ? <p>{editor.notice}</p> : null}
      <BlockInspector editor={editor} />
      <AiAssistant editor={editor} focusSignal={0} requestAdvice={requestAdvice} />
    </>}
  </fieldset>;
}

function LocalDraftImport({ store, disabled, onApply }: {
  store: DraftStore;
  disabled: boolean;
  onApply: (doc: CanvasDoc) => void;
}) {
  const action = useAction();
  const [entries, setEntries] = useState<Awaited<ReturnType<DraftStore["list"]>>>([]);
  const [selected, setSelected] = useState("");
  const [loaded, setLoaded] = useState(false);
  const [status, setStatus] = useState("");
  const choice = entries.find((entry) => `${entry.source}:${entry.design}` === selected) ?? null;
  function load() {
    void action.perform(() => store.list(), (items) => { setEntries(items); setLoaded(true); setSelected(""); });
  }
  return <details className="panel stack local-draft-import" onToggle={(event) => {
    if (event.currentTarget.open && !loaded && !action.busy) load();
  }}>
    <summary>Import local draft</summary>
    <p>Local drafts are read only here. Choose one explicitly to replace only this server draft’s diagram; RTL, parameters, ports and constraints are kept.</p>
    <button type="button" disabled={disabled || action.busy} onClick={load}>Refresh local drafts</button>
    <Notice error={action.error} />
    {loaded && !entries.length ? <p>No local drafts were found.</p> : null}
    {entries.length ? <label>Local draft
      <select value={selected} onChange={(event) => setSelected(event.target.value)}>
        <option value="">Choose a local draft</option>
        {entries.map((entry) => <option key={`${entry.source}:${entry.design}`} value={`${entry.source}:${entry.design}`} disabled={entry.doc === null}>
          {entry.design} · {entry.source}{entry.saved_at === null ? "" : ` · ${new Date(entry.saved_at).toLocaleString()}`}{entry.doc === null ? " · unreadable" : ""}
        </option>)}
      </select>
    </label> : null}
    {entries.filter((entry) => entry.error !== null).map((entry) => <p key={`${entry.source}:${entry.design}`} role="alert">
      {entry.design} · {entry.source}: {entry.error} The original local data was left untouched.
    </p>)}
    <button type="button" disabled={disabled || action.busy || choice?.doc == null} onClick={() => {
      if (!choice?.doc) return;
      onApply(choice.doc);
      setStatus(`Imported ${choice.design} from ${choice.source}. The local original was not changed.`);
    }}>Apply selected diagram</button>
    <p role="status">{status}</p>
  </details>;
}

function DraftEditor({ api, root, canManage = true, design, initial, version, requestedTask, requestedPlan }: PageProps & {
  design: DesignDetail;
  initial: DesignDraft | null;
  version: number;
  requestedTask: string | null;
  requestedPlan: string | null;
}) {
  const id = design.design_id;
  const [draft, setDraft] = useState(() => initial ?? initialDraft(design));
  const [savedVersion, setSavedVersion] = useState(version);
  const [dirty, setDirty] = useState(initial == null);
  const [diagramEpoch, setDiagramEpoch] = useState(0);
  const [fileIndex, setFileIndex] = useState(0);
  const [editorView, setEditorView] = useState<"rtl" | "diagram">("rtl");
  const [cursor, setCursor] = useState<number | null>(null);
  const [message, setMessage] = useState("");
  const [status, setStatus] = useState("");
  const [conflict, setConflict] = useState<Awaited<ReturnType<WorkspaceClient["draft"]>> | null>(null);
  const [left, setLeft] = useState("");
  const [right, setRight] = useState("");
  const [restore, setRestore] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const action = useAction();
  const read = useAction();
  const conflictRead = useAction();
  const key = useOperationKey();
  const localDrafts = useMemo(() => createDraftStore(), []);
  const history = useAbortableLoad((signal) => api.revisions(id, cursor, signal), [api, id, cursor]);
  const [diff, setDiff] = useState<unknown>(null);
  const file = draft.files[fileIndex];
  function edit(value: DesignDraft) { setDraft(value); setDirty(true); }
  function editDiagram(doc: CanvasDoc) {
    setDraft((current) => ({ ...current, diagram: { ...doc } }));
    setDirty(true);
  }
  function applyDiagram(imported: CanvasDoc) {
    editDiagram({ ...imported, design: design.design_key });
    setDiagramEpoch((value) => value + 1);
    setStatus("Diagram imported into the local draft. Save the server draft to persist it.");
  }
  function importDiagram(file: File) {
    void action.perform(async () => {
      if (file.size > 1024 * 1024) throw new Error("Diagram JSON exceeds 1 MiB.");
      const imported = parseDoc(JSON.parse(await file.text()));
      if (!imported) throw new Error("Diagram JSON is not a supported block diagram.");
      return imported;
    }, applyDiagram);
  }
  /** 把候选源码填进本地草稿：同路径覆盖，否则追加；entry_file 指向生成的主源文件。 */
  function applyGeneration(generated: DiagramGeneration) {
    const files = draft.files.map((item) => ({ ...item }));
    for (const candidate of generated.files) {
      const index = files.findIndex((item) => item.path === candidate.path);
      const next = { path: candidate.path, role: candidate.role, text: candidate.text };
      if (index >= 0) files[index] = next;
      else files.push(next);
    }
    const entry = generated.files.find((item) => item.role === "source");
    edit({ ...draft, files, entry_file: entry?.path ?? draft.entry_file });
    const index = entry ? files.findIndex((item) => item.path === entry.path) : -1;
    if (index >= 0) setFileIndex(index);
    setStatus("Candidate RTL applied to the local draft. Save the draft, commit a revision and run a real simulation before treating it as verified.");
  }
  function editFile(value: Partial<DesignDraft["files"][number]>) {
    if (!file) return;
    edit({ ...draft, entry_file: value.path !== undefined && draft.entry_file === file.path ? value.path : draft.entry_file,
      files: draft.files.map((item, index) => index === fileIndex ? { ...item, ...value } : item) });
  }
  function removeFile() {
    if (!file || draft.files.length < 2) return;
    const files = draft.files.filter((_, index) => index !== fileIndex);
    const entry_file = draft.entry_file === file.path
      ? files.find((item) => item.role === "source")?.path ?? ""
      : draft.entry_file;
    edit({ ...draft, files, entry_file });
    setFileIndex(0);
  }
  function addFile() {
    let suffix = draft.files.length + 1;
    while (draft.files.some((item) => item.path === `file-${suffix}.sv`)) suffix += 1;
    edit({ ...draft, files: [...draft.files, { path: `file-${suffix}.sv`, role: "source", text: "" }] });
    setFileIndex(draft.files.length);
    setEditorView("rtl");
  }
  function compareConflict(cause: unknown) {
    if (cause instanceof ApiError && cause.status === 409) void conflictRead.perform(() => api.draft(id), setConflict);
  }
  function afterCommit(revision: string) {
    setStatus(`Committed revision ${revision}`);
    setCursor(null);
    history.refresh();
  }
  function acceptServer(current: Awaited<ReturnType<WorkspaceClient["draft"]>>) {
    setDraft(current.draft ?? initialDraft(design)); setSavedVersion(current.version);
    setDirty(current.draft == null); setFileIndex(0); setConflict(null);
    setDiagramEpoch((value) => value + 1);
  }
  function saveDraft() {
    void action.perform(
      () => api.saveDraft(id, savedVersion, draft),
      (saved) => { setSavedVersion(saved.version); setDirty(false); setStatus(`Saved server draft v${saved.version}`); },
      compareConflict,
    );
  }
  function commitRevision() {
    void action.perform(
      () => api.commit(id, savedVersion, message),
      (result) => {
        if (result.created) setSavedVersion(savedVersion + 1);
        afterCommit(result.design_revision_id);
      },
      compareConflict,
    );
  }
  function restoreRevision(value: string) {
    const signature = JSON.stringify([value, savedVersion, message]);
    const operation = key.get(signature);
    void action.perform(async () => {
      const result = await api.restoreCommit(id, value, savedVersion, message, operation);
      return { result, current: await api.draft(id) };
    }, ({ result, current }) => { key.clear(); acceptServer(current); setConfirmed(false); afterCommit(result.design_revision_id); }, compareConflict);
  }
  return <section className="stack">
    <Notice error={action.error || read.error || conflictRead.error || history.error} /><p role="status">{status}</p>
    {conflict ? <section className="panel stack" aria-label="Draft conflict">
      <h2>Draft conflict</h2><p>Your local draft was kept. Server draft version: {conflict.version}.</p>
      <details><summary>Compare local and server draft</summary><h3>Local</h3><pre>{JSON.stringify(draft, null, 2)}</pre>
        <h3>Server</h3><pre>{JSON.stringify(conflict.draft, null, 2)}</pre></details>
      <button type="button" onClick={() => acceptServer(conflict)}>Discard local edits and load server draft</button>
      <button type="button" onClick={() => { setSavedVersion(conflict.version); setConflict(null); setDirty(true); }}>Keep local as next draft</button>
    </section> : null}
    <DesignWorkspace
      design={design}
      root={root}
      savedVersion={savedVersion}
      dirty={dirty}
      canManage={canManage}
      busy={action.busy || conflictRead.busy}
      conflict={!!conflict}
      onSave={saveDraft}
      onCommit={commitRevision}
      designPanel={<div className="design-workbench">
        <FileTree files={draft.files} selectedIndex={fileIndex} onSelect={setFileIndex} onAdd={addFile} disabled={action.busy || !canManage} />
        <div className="design-center stack">
          <div className="row wrap editor-view-switch" role="group" aria-label="Editor view">
            <button type="button" aria-pressed={editorView === "rtl"} onClick={() => setEditorView("rtl")}>RTL</button>
            <button type="button" aria-pressed={editorView === "diagram"} onClick={() => setEditorView("diagram")}>Diagram</button>
          </div>
          <div hidden={editorView !== "rtl"}>
            {file ? <RtlEditor file={file} disabled={action.busy || !canManage} onChange={(text) => editFile({ text })} /> : <p>Select a file to edit RTL.</p>}
          </div>
          <div className="stack" hidden={editorView !== "diagram"}>
            <LocalDraftImport store={localDrafts} disabled={action.busy || !canManage} onApply={applyDiagram} />
            <DraftDiagram key={diagramEpoch} designKey={design.design_key} diagram={draft.diagram}
              onChange={editDiagram} onImport={importDiagram} disabled={action.busy || !canManage} requestAdvice={api.canvasAdvice} />
            <GenerateRtlPanel api={api} designId={id} designKey={design.design_key} topModule={design.top_module}
              draftTopModule={draft.top_module} existingPaths={draft.files.map((item) => item.path)}
              diagram={draft.diagram} disabled={action.busy || !canManage} onApply={applyGeneration} />
          </div>
          <ProblemsPanel draft={draft} />
        </div>
        <DesignInspector design={design} draft={draft} file={file} disabled={action.busy || !canManage}
          onChange={(patch) => edit({ ...draft, ...patch })} onFileChange={editFile} onRemoveFile={removeFile} />
      </div>}
      revisionsPanel={<RevisionHistory
        items={history.data?.items ?? []}
        nextBeforeSeq={history.data?.next_before_seq ?? null}
        loading={history.loading}
        canManage={canManage}
        dirty={dirty}
        conflict={!!conflict}
        busy={action.busy || conflictRead.busy}
        compareBusy={read.busy}
        cursor={cursor}
        left={left}
        right={right}
        diff={diff}
        restore={restore}
        confirmed={confirmed}
        onLatest={() => setCursor(null)}
        onOlder={() => { if (history.data?.next_before_seq != null) setCursor(history.data.next_before_seq); }}
        onLeft={setLeft}
        onRight={setRight}
        onCompare={() => { setDiff(null); void read.perform(() => api.revisionDiff(id, left, right), setDiff); }}
        onRestoreInput={(value) => { setRestore(value); setConfirmed(false); }}
        onRestoreCommit={restoreRevision}
        onConfirmed={setConfirmed}
      />}
      verificationPanel={<div className="stack">
        <VerificationTaskPanel api={api} root={root} designId={id} designTop={design.top_module}
          canManage={canManage} requestedTask={requestedTask} requestedPlan={requestedPlan} />
        <label>Revision message <input value={message} onChange={(event) => setMessage(event.target.value)} /></label>
      </div>}
      runsPanel={<DesignRunsPanel api={api} root={root} designId={id} />}
    />
  </section>;
}

function NewRunRoute(props: PageProps) {
  const { designId = "" } = useParams();
  const [query] = useSearchParams();
  const requested = query.get("revision") || null;
  const taskId = query.get("task") || null;
  const planId = query.get("plan") || null;
  if (!props.canManage) return <section><h1>Verify design</h1><p role="alert">Your role can view execution evidence but cannot create runs.</p></section>;
  return <VerifyPanel key={[designId, requested, taskId, planId].join(":")} {...props} id={designId}
    requested={requested} requestedTask={taskId} requestedPlan={planId} />;
}

function VerifyPanel({ api, root, id, requested, requestedTask, requestedPlan }: PageProps & {
  id: string;
  requested: string | null;
  requestedTask: string | null;
  requestedPlan: string | null;
}) {
  const navigate = useNavigate();
  const page = useAbortableLoad((signal) => Promise.all([
    api.design(id, signal), api.revisions(id, null, signal), api.profiles(signal),
    requestedTask && requestedPlan ? api.task(id, requestedTask, signal) : Promise.resolve(null),
    requestedTask && requestedPlan ? api.plan(requestedTask, requestedPlan, signal) : Promise.resolve(null),
  ]), [api, id, requestedTask, requestedPlan]);
  const [revision, setRevision] = useState<string | null>(requested);
  const [profile, setProfile] = useState("");
  const [resources, setResources] = useState<ResourceRequestV3 | null>(null);
  const [clamp, setClamp] = useState(false);
  const action = useAction();
  const key = useOperationKey();
  const [design, history, profiles, task, plan] = page.data ?? [];
  const bindingRequested = requestedTask !== null || requestedPlan !== null;
  const bindingReady = !bindingRequested || (!!task && !!plan && task.design_id === id && plan.task_id === task.task_id);
  const bindingError = bindingRequested && (!requestedTask || !requestedPlan)
    ? "A task-bound run requires both task and plan query parameters."
    : task && plan && (task.design_id !== id || plan.task_id !== task.task_id)
      ? "The requested task or plan does not belong to this design."
      : "";
  // Task 入口只预填上下文，Revision 必须由用户显式选择；直接 Run 仍默认使用 Head。
  const revisionId = revision ?? (bindingRequested ? null : design?.head_revision_id);
  const selected = useAbortableLoad((signal) => revisionId ? api.revision(id, revisionId, signal) : Promise.resolve(null), [api, id, revisionId]);
  const profileId = (item: { workflow_id: string; version: number }) => `${item.workflow_id}@${item.version}`;
  const desiredProfile = plan ? `${plan.profile}@${plan.profile_version}` : profile;
  const workflow = profiles?.items.find((item) => profileId(item) === desiredProfile) ?? (!desiredProfile ? profiles?.items[0] : undefined);
  const limits = plan?.resources ?? resources ?? profiles?.default_resources;
  const clampValue = plan?.accept_clamp ?? clamp;
  const pinned = !selected.loading && !selected.error && selected.data?.revision.design_revision_id === revisionId ? selected.data : null;
  const workflowMatchesPlan = !plan || (!!workflow && workflow.workflow_id === plan.profile && workflow.version === plan.profile_version);

  useEffect(() => {
    if (!plan) return;
    setProfile(`${plan.profile}@${plan.profile_version}`);
    setResources({ ...plan.resources });
    setClamp(plan.accept_clamp);
  }, [plan]);

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!revisionId || !workflow || !limits || !pinned || page.error || !bindingReady || !workflowMatchesPlan || task?.status === "archived") return;
    const body: RunSubmission = {
      design_revision_id: revisionId,
      profile: workflow.workflow_id,
      profile_version: workflow.version,
      top_module: plan ? plan.top_module : pinned.revision.top_module,
      resources: limits,
      accept_clamp: clampValue,
    };
    if (task && plan) {
      body.verification_task_id = task.task_id;
      body.verification_plan_version_id = plan.plan_version_id;
    }
    void action.perform(() => api.submit(id, body, key.get(JSON.stringify(body))), ({ run }) => {
      key.clear(); navigate(`${root}/runs/${run.run_id}`);
    });
  }

  return <section className="stack verify-panel"><nav aria-label="Design verification breadcrumb" className="row wrap">
    <Link to={`${root}/designs/${id}/canvas`}>← Back to Design</Link></nav>
    <header className="page-heading"><div><p className="eyebrow">Design verification</p><h1>Verify {design?.display_name ?? id}</h1>
      <p className="muted">Runs execute an immutable Revision. Saving a Draft never changes an existing Revision or Run.</p></div></header>
    <CapabilityNotice error={page.error || selected.error || action.error} />
    {bindingError ? <p role="alert">{bindingError}</p> : null}
    {bindingRequested ? <section className="panel stack" aria-labelledby="verification-context-heading">
      <h2 id="verification-context-heading">Verification context</h2>
      {task && plan ? <>
        <p><Link to={`${root}/designs/${id}/tasks/${encodeURIComponent(task.task_id)}?plan=${encodeURIComponent(plan.plan_version_id)}`}>{task.name}</Link> · Plan v{plan.version}</p>
        <p><code>{task.task_id}</code> · <code>{plan.plan_version_id}</code> · <code>{plan.checksum}</code></p>
        <p>Profile, resources, top module and clamp policy are fixed by this immutable Plan. Create a new Plan to change them.</p>
      </> : <p>Loading the requested task and plan…</p>}
      {task?.status === "archived" ? <p role="alert">Archived tasks keep existing runs readable but cannot create new runs.</p> : null}
    </section> : null}
    {!page.error && design && history && profiles ? <form onSubmit={submit}>
      {!profiles.items.length ? <p role="alert">No approved workflow profile is available in this workspace. Verification cannot be submitted.</p> : null}
      <fieldset className="stack" disabled={action.busy}>
        <legend>Fixed inputs for {design.display_name}</legend>
        <label>Committed revision <select value={revisionId ?? ""} onChange={(e) => setRevision(e.target.value)} required>
          <option value="" disabled>Choose a committed revision</option>
          {revisionId && !history.items.some((entry) => entry.design_revision_id === revisionId) ? <option value={revisionId}>{revisionId}</option> : null}
          {history.items.map((item) => <option key={item.design_revision_id} value={item.design_revision_id}>Revision {item.seq} · {item.design_revision_id}</option>)}
        </select></label>
        {pinned ? <dl><dt>Snapshot</dt><dd><code>{pinned.revision.snapshot_hash}</code></dd><dt>Revision top module</dt><dd>{pinned.revision.top_module}</dd>
          <dt>Verification package</dt><dd>{pinned.revision.verification_package}</dd><dt>Constraints</dt><dd>{pinned.constraints.map((c) => c.name).join(", ") || "None"}</dd>
          <dt>Parameters</dt><dd><code>{JSON.stringify(pinned.parameters)}</code></dd></dl> : null}
        <label>Top module <input readOnly value={plan ? plan.top_module ?? "" : pinned?.revision.top_module ?? ""} /></label>
        {plan ? <p>{plan.top_module === null ? "This Plan uses the selected revision top; the Run request keeps top_module as null." : `This Plan overrides the revision top with ${plan.top_module}.`}</p> : null}
        <label>Workflow profile <select value={workflow ? profileId(workflow) : ""} onChange={(e) => setProfile(e.target.value)} disabled={bindingRequested} required>
          {!profiles.items.length ? <option value="">No approved workflow</option> : null}
          {profiles.items.map((item) => <option key={profileId(item)} value={profileId(item)}>{profileId(item)}</option>)}
        </select></label>
        {workflow ? <p>{workflow.stages.map((stage) => stage.kind).join(" → ")}</p> : null}
        {plan && !workflowMatchesPlan ? <p role="alert">The service no longer enables this Plan’s workflow profile.</p> : null}
        {limits ? ([ ["cpus", "CPUs"], ["memory_mib", "Memory (MiB)"], ["timeout_s", "Timeout (seconds)"] ] as const).map(([name, label]) =>
          <label key={name}>{label} <input type="number" min={1} step={1} required disabled={bindingRequested}
            value={Number.isFinite(limits[name]) ? limits[name] : ""}
            onChange={(e) => setResources({ ...limits, [name]: e.target.valueAsNumber })} /></label>) : null}
        <label><input type="checkbox" disabled={bindingRequested} checked={clampValue} onChange={(e) => setClamp(e.target.checked)} /> Accept server resource limits</label>
        <button disabled={!pinned || !workflow || !limits || !bindingReady || !workflowMatchesPlan || task?.status === "archived"}>Submit run</button>
      </fieldset>
    </form> : null}
  </section>;
}

function Runs({ api, root }: PageProps) {
  const list = useAbortableLoad((signal) => Promise.all([api.runs(signal), api.designs(signal)]), [api]);
  const [runs, designs] = list.data ?? [];
  return <section className="stack"><header className="page-heading"><div><p className="eyebrow">Verification</p><h1>All Runs</h1>
    <p className="muted">Current workspace · at most 100 runs loaded · search, filters and sorting are client-side.</p></div>
    <button type="button" className="button" onClick={list.refresh} disabled={list.loading}>Refresh runs</button></header>
    {list.error && list.data ? <p role="status" className="muted">Showing the last loaded data. Refresh failed: {list.error instanceof Error ? list.error.message : "request failed"}.</p> : null}
    <CapabilityNotice error={list.error} onRetry={list.refresh} capability="Unified runs" />
    {list.loading && !list.data ? <p role="status">Loading runs…</p> : null}
    {!list.error && list.data ? runs && designs ? <RunTable runs={runs} designs={designs.items} root={root} /> : null : null}
  </section>;
}

function RunRoute(props: PageProps & { client: EnterpriseClient; scope: SpaceRefV3; report?: boolean }) {
  const { runId = "" } = useParams();
  const [query] = useSearchParams();
  const raw = query.get("manifest");
  const version = raw && /^[1-9][0-9]*$/.test(raw) && Number.isSafeInteger(Number(raw)) ? Number(raw) : null;
  if (raw !== null && version === null) return <p role="alert">Invalid manifest version.</p>;
  return <RunDetails key={`${runId}:${props.report ? "report" : "run"}`} {...props} id={runId} pinnedVersion={version} />;
}

function RunDetails({ api, root, client, scope, id, pinnedVersion, canManage, report = false }: PageProps & {
  client: EnterpriseClient; scope: SpaceRefV3; id: string; pinnedVersion: number | null; report?: boolean;
}) {
  const detail = useAbortableLoad((signal) => api.run(id, signal), [api, id]);
  const repair = useAbortableLoad((signal) => api.agentTrace(id, signal), [api, id]);
  const run = detail.data?.run;
  const follow = !detail.error && !!run && (ACTIVE_RUNS.has(run.state) || !run.manifest
    || (run.state === "FAILED" && !run.cancel_requested_at));
  const refresh = () => { detail.refresh(); repair.refresh(); };
  return <section className="stack">
    <nav aria-label={report ? "Report breadcrumb" : "Run breadcrumb"} className="row wrap">
      <Link to={`${root}/reports`}>← All Reports</Link>
      <Link to={`${root}/runs`}>All Runs</Link>
    </nav>
    <h1>{report ? "Report" : "Run"} {id}</h1>
    <CapabilityNotice error={detail.error} onRetry={detail.refresh} capability={report ? "Report" : "Run"} />
    {detail.loading && !detail.data ? <p role="status">Loading execution evidence…</p> : null}
    {detail.error && detail.data ? <p role="status" className="muted">Refresh failed. Previously loaded evidence is hidden until access is confirmed.</p> : null}
    {detail.data && !detail.error ? <RunActivity client={client} scope={scope} id={id}
      active={follow} onRefresh={refresh} /> : null}
    {detail.data && !detail.error ? <ReportView api={api} client={client} scope={scope} root={root} id={id}
      detail={detail.data} pinnedVersion={pinnedVersion} canManage={canManage} report={report} onRefresh={refresh} /> : null}
    {detail.data && !detail.error ? <AgentRepairPanel api={api} client={client} scope={scope} root={root}
      run={detail.data.run} stages={detail.data.stages} metadata={repair} canManage={canManage}
      loadingRun={detail.loading} onRefresh={refresh} /> : null}
  </section>;
}

function Reports({ api, root }: PageProps) {
  const list = useAbortableLoad((signal) => Promise.all([
    api.runs(signal), api.overview(signal), api.designs(signal),
  ]), [api]);
  const [runs, overview, designs] = list.data ?? [];
  return <section className="stack">
    <header className="page-heading"><div><p className="eyebrow">Verification</p><h1>Reports</h1>
      <p className="muted">Authoritative manifests, artifacts and execution diagnostics. No result is inferred from run state alone.</p></div>
      <button type="button" className="button" onClick={list.refresh} disabled={list.loading}>Refresh reports</button></header>
    {list.error && list.data ? <p role="status" className="muted">Showing the last loaded data. Refresh failed.</p> : null}
    <CapabilityNotice error={list.error} onRetry={list.refresh} capability="Published reports" />
    {list.loading && !list.data ? <p role="status">Loading reports…</p> : null}
    {!list.error && list.data && runs && overview && designs ?
      <ReportsList api={api} runs={runs} recentResults={overview.recent_results} designs={designs.items} root={root} /> : null}
  </section>;
}
