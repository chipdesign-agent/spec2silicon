import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { Link, Navigate, Route, Routes, useLocation, useNavigate, useParams, useSearchParams } from "react-router-dom";

import { ApiError } from "../api/shared";
import { CheckoutBar, ReviewContext, useCollaboration } from "../components/DesignCollaboration";
import { createEnterpriseClient, type EnterpriseClient, type ModelSelection, type ResourceRequestV3, type SpaceRefV3, type WorkspaceModelRequest } from "../api/enterprise";
import type { IdeDesignClient } from "../api/ideDesigns";
import { bindIdeVerification, type IdeVerificationClient } from "../api/ideVerification";
import { ACTIVE_RUNS, type DesignTimelineRunView, type LogicalRunView, type RunSubmission, type WorkspaceClient } from "../api/workspace";
import { CapabilityNotice } from "../components/CapabilityNotice";
import { RunTable } from "../components/runs/RunTable";
import { ExecutionNav } from "../components/ExecutionNav";
import { useT } from "../i18n/I18nContext";
import { MigrationNotice } from "../components/MigrationNotice";
import { ReportView } from "../components/reports/ReportView";
import { ReportsList } from "../components/reports/ReportsList";
import { WorkspaceTasksPage } from "./WorkspaceTasksPage";
import { RunActivity } from "../components/reports/RunActivity";
import { NotificationFeed } from "../components/activity/NotificationFeed";
import { AgentRepairPanel } from "../components/reports/AgentRepairPanel";
import { WaveformPage } from "./WaveformPage";
import { WorkspaceModelProvider } from "../components/WorkspaceModelPicker";
import { OrfsRunPanel } from "../components/orfs/OrfsRunPanel";
import { useAbortableLoad } from "../hooks/useAbortableLoad";
import { useAction } from "../hooks/useAction";
import { useOperationKey } from "../hooks/useOperationKey";
import { useEnterpriseSession } from "../hooks/useEnterpriseSession";
import { DesignFilesPage } from "./DesignFilesPage";
import { DesignOverviewPage } from "./DesignOverviewPage";
import { DesignRevisionsPage } from "./DesignRevisionsPage";
import { DesignRunTimelinePage } from "./DesignRunTimelinePage";
import { DesignReportsPage } from "./DesignRunsPage";
import { DesignTasksPage, DesignTaskDetailPage } from "./DesignTasksPage";
import { DesignVerifyPage } from "./DesignVerifyPage";
import { DesignWorkflowPage } from "./DesignWorkflowPage";
import { DesignsPage } from "./DesignsPage";
import { DesignCanvasPage } from "./DesignCanvasPage";
import { RtlRevisionPage } from "./RtlRevisionPage";
import { ImplementationCanvasPage } from "./ImplementationCanvasPage";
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
  // 侧栏在 `/workspaces/*` 之外只能靠这份记忆找到「当前空间」，进到任一空间就刷新它。
  useEffect(() => { rememberWorkspace(scope); }, [scope]);
  const session = useEnterpriseSession(client);
  useEffect(() => {
    window.addEventListener("focus", session.refresh);
    return () => window.removeEventListener("focus", session.refresh);
  }, [session.refresh]);
  const membership = session.spaces.find((space) =>
    space.tenant === tenant && space.project === project && space.workspace === workspace);
  const allowed = !session.error && membership !== undefined;
  const canManage = membership?.role !== "viewer" && membership?.role !== "auditor";
  if (session.needsLogin) return <main className="content"><h1>Sign in to your workspace</h1>
    <button type="button" className="button button-primary" onClick={() => session.login()}>Sign in</button></main>;
  if (session.loading && !allowed) return <main className="content">Loading session…</main>;
  if (!allowed) return <main className="content"><h1>Workspace access unavailable</h1><Notice error={session.error} />
    <Link to="/projects">Choose a workspace</Link></main>;
  const subject = session.data?.subject ?? "";
  return <AuthorizedWorkspace key={`${root}:${subject}:${membership.role}`} client={client} scope={scope} root={root} subject={subject} canManage={canManage} />;
}

function AuthorizedWorkspace({ client, scope, root, subject, canManage }: { client: EnterpriseClient; scope: SpaceRefV3; root: string; subject: string; canManage: boolean }) {
  const location = useLocation();
  const canvasRoute = /\/designs\/[^/]+\/(?:canvas|implementation)\/?$/.test(location.pathname);
  const choice = useRef<ModelSelection>();
  const requests = useRef(new AbortController());
  useEffect(() => {
    const controller = new AbortController();
    requests.current = controller;
    return () => controller.abort();
  }, []);
  const binding = useMemo<WorkspaceModelRequest>(() => () => ({ selection: choice.current, signal: requests.current.signal, subject }), [subject]);
  const api = useMemo(() => client.workspace(scope, binding), [client, scope, binding]);
  const ide = useMemo(() => client.ide(scope, binding), [client, scope, binding]);
  const vf = useMemo(() => bindIdeVerification(ide.request, scope), [ide, scope]);
  const collabId = location.pathname.match(/\/designs\/([^/]+)\/(canvas|files|revisions|implementation|overview)(?:\/|$)/)?.[1] ?? "";
  const collaboration = useCollaboration(api,collabId,root);
  const editable = canManage && !collaboration.locked;
  return <WorkspaceModelProvider client={client} scope={scope} onSelect={(model) => { choice.current = model; }}>
    <div className={`stack workspace-flow-root${canvasRoute ? " workspace-flow-canvas" : ""}`}>
    <ReviewContext.Provider value={collaboration}>
    {collabId && <CheckoutBar session={collaboration}/>}
    <Routes>
      <Route index element={<Navigate to="designs" replace />} />
      <Route path="overview" element={<Overview api={api} root={root} />} />
      <Route path="designs" element={<DesignsPage ide={ide} root={root} canManage={canManage} />} />
      <Route path="designs/:designId" element={<Navigate
        to={{ pathname: "overview", search: location.search, hash: location.hash }} replace />} />
      <Route path="designs/:designId/overview" element={<DesignOverviewRoute ide={ide} api={api} root={root} canManage={canManage} />} />
      <Route path="designs/:designId/revisions" element={<DesignRevisionsRoute ide={ide} root={root} canManage={editable} />} />
      <Route path="designs/:designId/files" element={<DesignFilesRoute ide={ide} root={root} canManage={editable} />} />
      <Route path="designs/:designId/canvas" element={<CanvasRoute api={api} client={client} scope={scope} ide={ide} root={root} canManage={editable} />} />
      <Route path="designs/:designId/canvas/rtl/:revisionId" element={<RtlRevisionRoute ide={ide} root={root} canManage={canManage} />} />
      <Route path="designs/:designId/tasks" element={<DesignTasksRoute api={api} root={root} canManage={canManage} />} />
      <Route path="designs/:designId/tasks/:taskId" element={<DesignTaskDetailRoute api={api} root={root} canManage={canManage} />} />
      <Route path="designs/:designId/tasks/:taskId/workflow" element={<DesignWorkflowRoute api={api} ide={ide} vf={vf} root={root} canManage={canManage} />} />
      <Route path="designs/:designId/tasks/:taskId/verify" element={<DesignVerifyRoute api={api} ide={ide} vf={vf} root={root} canManage={canManage} />} />
      <Route path="designs/:designId/runs" element={<DesignRunsRoute api={api} root={root} />} />
      <Route path="designs/:designId/reports" element={<DesignReportsRoute api={api} scope={scope} root={root} />} />
      <Route path="designs/:designId/run" element={<VerifyRedirect />} />
      <Route path="designs/:designId/verify" element={<NewRunRoute api={api} root={root} canManage={canManage} />} />
      <Route path="designs/:designId/implementation" element={<ImplementationRoute api={api} ide={ide} vf={vf} root={root} canManage={canManage} />} />
      <Route path="runs" element={<Runs api={api} root={root} />} />
      <Route path="tasks" element={<WorkspaceTasksPage api={api} root={root} />} />
      <Route path="runs/:runId" element={<RunRoute api={api} client={client} scope={scope} root={root} canManage={canManage} />} />
      <Route path="runs/:runId/waveforms/:stageId/:artifactName" element={<WaveformPage api={api} scope={scope} root={root} />} />
      <Route path="legacy-runs/:legacyRunId" element={<MigrationNotice path="Historical run" />} />
      <Route path="results" element={<Navigate to="../reports" replace />} />
      <Route path="reports" element={<Reports api={api} scope={scope} root={root} />} />
      <Route path="reports/:runId" element={<RunRoute api={api} client={client} scope={scope} root={root} canManage={canManage} report />} />
      <Route path="*" element={<h1>Workspace page not found</h1>} />
    </Routes>
    </ReviewContext.Provider>
    </div>
  </WorkspaceModelProvider>;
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

function DesignOverviewRoute({ ide, api, root, canManage }: { ide: IdeDesignClient; api: WorkspaceClient; root: string; canManage: boolean }) {
  const { designId = "" } = useParams();
  return <DesignOverviewPage key={designId} ide={ide} api={api} root={root} canManage={canManage} designId={designId} />;
}

function DesignRevisionsRoute({ ide, root, canManage }: { ide: IdeDesignClient; root: string; canManage: boolean }) {
  const { designId = "" } = useParams();
  return <DesignRevisionsPage key={designId} ide={ide} root={root} canManage={canManage} designId={designId} />;
}

function RtlRevisionRoute({ ide, root, canManage }: { ide: IdeDesignClient; root: string; canManage: boolean }) {
  const { designId = "", revisionId = "" } = useParams();
  return <RtlRevisionPage key={`${designId}:${revisionId}`} ide={ide} root={root} canManage={canManage}
    designId={designId} revisionId={revisionId} />;
}

function DesignFilesRoute({ ide, root, canManage }: { ide: IdeDesignClient; root: string; canManage: boolean }) {
  const { designId = "" } = useParams();
  return <DesignFilesPage key={designId} ide={ide} root={root} canManage={canManage} designId={designId} />;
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
  return <DesignRunTimelinePage key={designId} api={api} root={root} designId={designId} />;
}

function DesignReportsRoute({ api, scope, root }: PageProps & { scope: SpaceRefV3 }) {
  const { designId = "" } = useParams();
  return <DesignReportsPage key={designId} api={api} scope={scope} root={root} designId={designId} />;
}

/**
 * Implementation Canvas 必须经由本包装组件取 `designId`：`useParams()` 只能读到
 * **它自己所在路由**的参数，写在 `<Route element={...}>` 的 JSX 里会在父组件
 * （WorkspaceFlow）渲染期求值，拿到的是父路由参数（designId 为 undefined），
 * 面板会因此去请求 `designs/undefined/revisions` 并被 422 挡住。
 */
function ImplementationRoute({ api, ide, vf, root, canManage = false }: VerifyPageProps) {
  const { designId = "" } = useParams();
  const [query] = useSearchParams();
  return <ImplementationCanvasPage key={designId} api={api} ide={ide} vf={vf} root={root} canManage={canManage}
    designId={designId} initialRunId={query.get("run")} openCopilot={query.get("copilot") === "1"} />;
}

/** 所有设计进入同一工作台；草稿 authority 只影响数据加载和编辑权限。 */
function CanvasRoute(props: PageProps & { client: EnterpriseClient; scope: SpaceRefV3; ide: IdeDesignClient }) {
  const { api, client, scope, ide, root, canManage = false } = props;
  const [selectedRun, setSelectedRun] = useState<DesignTimelineRunView | null>(null);
  const { tenant = "", project = "", workspace = "", designId = "" } = useParams();
  const [query] = useSearchParams();
  useEffect(() => { setSelectedRun(null); }, [designId]);
  const activeRun = selectedRun?.design_id === designId ? selectedRun : null;
  const taskId = query.get("task");
  const planId = query.get("plan");
  // 记下最近打开的画布：侧栏的 Canvas 入口据此直达，而不是每次都从设计列表点进来。
  useEffect(() => {
    rememberDesign({ tenant, project, workspace }, designId);
  }, [tenant, project, workspace, designId]);
  return <DesignCanvasPage key={designId} api={api} client={client} scope={scope} ide={ide} root={root}
    canManage={canManage} designId={designId} selectedRun={activeRun} onRunSelected={setSelectedRun}
    simulationPanel={<VerifyPanel api={api} root={root} id={designId} requested={activeRun?.design_revision_id ?? null}
      requestedTask={taskId} requestedPlan={planId} embedded />}
    synthesisPanel={<OrfsRunPanel api={api} ide={ide} designId={designId} canManage={canManage}
      initialRevisionId={activeRun?.design_revision_id} />} />;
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

function VerifyPanel({ api, root, id, requested, requestedTask, requestedPlan, embedded = false, draftDirty = false }: PageProps & {
  id: string;
  requested: string | null;
  requestedTask: string | null;
  requestedPlan: string | null;
  embedded?: boolean;
  draftDirty?: boolean;
}) {
  const navigate = useNavigate();
  const [submittedRun, setSubmittedRun] = useState<string | null>(null);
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
  useEffect(() => { if (requested) setRevision(requested); }, [requested]);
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
      key.clear();
      if (embedded) setSubmittedRun(run.run_id);
      else navigate(`${root}/runs/${run.run_id}`);
    });
  }

  return <section className={`stack verify-panel${embedded ? " verify-panel-embedded" : ""}`}><nav aria-label="Design verification breadcrumb" className="row wrap">
    <Link to={`${root}/designs/${id}/canvas`}>← Back to Design</Link></nav>
    <header className="verify-toolbar"><div><span className="eyebrow">RUN SETUP</span><h1>{design?.display_name ?? "Verify design"}</h1></div>
      <span className="verify-revision-state">{revisionId ? `Revision ${revisionId.slice(0, 8)}` : "Select revision"}</span></header>
    {embedded && draftDirty ? <p className="notice notice-warn">The editor has unsaved changes. This run will use only the committed revision selected below.</p> : null}
    {submittedRun ? <p role="status" className="notice notice-ok">Run queued: <Link to={`${root}/runs/${submittedRun}`}>{submittedRun}</Link>. Backend evidence will appear when published.</p> : null}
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
        <legend>Run configuration</legend>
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
  // 只取设计命名表；Run 索引的过滤、排序与翻页全部由 RunTable 向服务端要。
  // 设计表加载失败也要照常出表格：行会退化成按 ID 显示设计，不至于把用户拒在门外。
  const designs = useAbortableLoad((signal) => api.designs(signal), [api]);
  const [query] = useSearchParams();
  const designId = query.get("design") || undefined;
  const [activityOpen, setActivityOpen] = useState(false);
  return <section className="stack execution-page execution-runs-page"><ExecutionNav root={root} current="runs" designId={designId} />
    <header className="execution-page-heading"><h1>Runs</h1>
      <button type="button" className="button" aria-expanded={activityOpen} onClick={() => setActivityOpen(!activityOpen)}>Activity</button>
    </header>
    <CapabilityNotice error={designs.error} onRetry={designs.refresh} capability="Design names" />
    <div hidden={activityOpen}>{designs.data || designs.error
      ? <RunTable api={api} designs={designs.data?.items ?? []} root={root} designId={designId} includePhysical /> : null}</div>
    {activityOpen ? <NotificationFeed api={api} root={root} heading="Workspace activity" /> : null}
  </section>;
}

function RunRoute(props: PageProps & { client: EnterpriseClient; scope: SpaceRefV3; report?: boolean }) {
  const { runId = "" } = useParams();
  const [query] = useSearchParams();
  const raw = query.get("manifest");
  const version = raw && /^[1-9][0-9]*$/.test(raw) && Number.isSafeInteger(Number(raw)) ? Number(raw) : null;
  if (raw !== null && version === null) return <p role="alert">Invalid manifest version.</p>;
  return <RunDetails key={`${runId}:${props.report ? "report" : "run"}`} {...props} id={runId}
    pinnedVersion={version} designId={query.get("design") || undefined} stageId={query.get("stage") || undefined} />;
}

function RunDetails({ api, root, client, scope, id, pinnedVersion, designId, stageId, canManage, report = false }: PageProps & {
  client: EnterpriseClient; scope: SpaceRefV3; id: string; pinnedVersion: number | null; designId?: string; stageId?: string; report?: boolean;
}) {
  const t = useT();
  const [panel, setPanel] = useState<"console" | "repair" | null | undefined>(undefined);
  const detail = useAbortableLoad((signal) => api.run(id, signal), [api, id]);
  const repair = useAbortableLoad((signal) => api.agentTrace(id, signal), [api, id]);
  const run = detail.data?.run;
  const visiblePanel = panel !== undefined ? panel : run && ACTIVE_RUNS.has(run.state) ? "console"
    : run?.state === "FAILED" && !stageId ? "repair" : null;
  const follow = !detail.error && !!run && (ACTIVE_RUNS.has(run.state) || !run.manifest
    || (run.state === "FAILED" && !run.cancel_requested_at));
  const refresh = () => { detail.refresh(); repair.refresh(); };
  return <section className="stack execution-page rc-detail">
    <h1 className="sr-only">{report ? "Report" : "Run"} {id}</h1>
    <header className="rc-detail-toolbar">
      <ExecutionNav root={root} current={report ? "reports" : "runs"} designId={designId} />
      {detail.data && !detail.error && (["console", "repair"] as const).map(name =>
        <button type="button" className="button small" key={name} aria-controls={`run-${name}`}
          aria-expanded={visiblePanel === name} onClick={() => setPanel(visiblePanel === name ? null : name)}>
          {t(`tasks.${name}`)}
        </button>)}
    </header>
    <CapabilityNotice error={detail.error} onRetry={detail.refresh} capability={report ? "Report" : "Run"} />
    {detail.loading && !detail.data ? <p role="status">Loading execution evidence…</p> : null}
    {detail.error && detail.data ? <p role="status" className="muted">Refresh failed. Previously loaded evidence is hidden until access is confirmed.</p> : null}
    {detail.data && !detail.error ? <>
      {/* Keep the event subscription alive even when the console is collapsed. */}
      <div id="run-console" className="rc-detail-dock" hidden={visiblePanel !== "console"}>
        <RunActivity api={api} client={client} scope={scope} id={id} root={root} active={follow}
          expanded={visiblePanel === "console"} onRefresh={refresh} />
      </div>
      <div id="run-repair" className="rc-detail-dock" hidden={visiblePanel !== "repair"}>
        <AgentRepairPanel api={api} client={client} scope={scope} root={root}
          run={detail.data.run} stages={detail.data.stages} metadata={repair} canManage={canManage}
          loadingRun={detail.loading} onRefresh={refresh} />
      </div>
      <ReportView api={api} client={client} scope={scope} root={root} id={id} stageId={stageId}
        detail={detail.data} pinnedVersion={pinnedVersion} canManage={canManage} report={report} onRefresh={refresh} />
    </> : null}
  </section>;
}

function Reports({ api, scope, root }: PageProps & { scope: SpaceRefV3 }) {
  // 报告索引本身由 ReportsList 向服务端要（过滤/排序/翻页全在 SQL）；这里只取设计名单用于显示名称。
  const list = useAbortableLoad((signal) => api.designs(signal), [api]);
  const [query] = useSearchParams();
  const designId = query.get("design") || undefined;
  return <section className="stack execution-page"><ExecutionNav root={root} current="reports" designId={designId} />
    <header className="execution-page-heading"><h1>Reports</h1></header>
    <CapabilityNotice error={list.error} onRetry={list.refresh} capability="Designs" />
    <ReportsList api={api} scope={scope} designs={list.data?.items ?? []} root={root} designId={designId} />
  </section>;
}
