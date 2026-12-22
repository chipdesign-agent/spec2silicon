/** Verification Task 是长期上下文；Plan 只追加，验证结论始终来自固定 Run 的真实证据。 */
import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { ApiError } from "../api/shared";
import type { ResourceRequestV3 } from "../api/enterprise";
import type {
  VerificationPlanBody,
  VerificationPlanCreateRequest,
  VerificationTaskStatus,
  VerificationTaskView,
  WorkflowProfile,
  WorkspaceClient,
} from "../api/workspace";
import { useAbortableLoad } from "../hooks/useAbortableLoad";

interface TaskPanelProps {
  api: WorkspaceClient;
  root: string;
  designId: string;
  designTop: string;
  canManage: boolean;
  requestedTask: string | null;
  requestedPlan: string | null;
}

function Notice({ error }: { error: unknown }) {
  if (!error) return null;
  const message = error instanceof ApiError
    ? `${error.code || "REQUEST_FAILED"} (${error.status})`
    : error instanceof Error ? error.message : "Request failed.";
  return <p role="alert" className="inline-error">{message}</p>;
}

function useWriteAction() {
  const locked = useRef(false);
  const mounted = useRef(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);
  async function perform<T>(work: () => Promise<T>, apply?: (value: T) => void, reject?: (cause: unknown) => void) {
    if (locked.current) return;
    locked.current = true;
    setBusy(true);
    setError(null);
    try {
      const result = await work();
      if (mounted.current) apply?.(result);
    } catch (cause) {
      if (mounted.current) {
        setError(cause);
        reject?.(cause);
      }
    } finally {
      locked.current = false;
      if (mounted.current) setBusy(false);
    }
  }
  return { busy, error, perform };
}

function useOperationKey() {
  const pending = useRef<{ signature: string; key: string } | null>(null);
  return {
    get(signature: string) {
      if (pending.current?.signature !== signature) pending.current = { signature, key: crypto.randomUUID() };
      return pending.current.key;
    },
    clear() { pending.current = null; },
  };
}

function profileId(profile: Pick<WorkflowProfile, "workflow_id" | "version">): string {
  return `${profile.workflow_id}@${profile.version}`;
}

function planProfileId(plan: VerificationPlanBody): string {
  return `${plan.profile}@${plan.profile_version}`;
}

function formatResources(resources: ResourceRequestV3): string {
  return `${resources.cpus} CPU · ${resources.memory_mib} MiB · ${resources.timeout_s}s`;
}

function planBody(profile: WorkflowProfile, resources: ResourceRequestV3, topModule: string, acceptClamp: boolean): VerificationPlanBody {
  return {
    profile: profile.workflow_id,
    profile_version: profile.version,
    resources,
    top_module: topModule.trim() || null,
    accept_clamp: acceptClamp,
  };
}

export function VerificationTaskPanel({ api, root, designId, designTop, canManage, requestedTask, requestedPlan }: TaskPanelProps) {
  const [params, setParams] = useSearchParams();
  const tasks = useAbortableLoad((signal) => api.tasks(designId, true, signal), [api, designId]);
  const [selectedTaskId, setSelectedTaskId] = useState<string | null>(requestedTask);
  const action = useWriteAction();
  const operation = useOperationKey();

  useEffect(() => {
    if (!tasks.data) return;
    const ids = new Set(tasks.data.items.map((task) => task.task_id));
    const next = requestedTask !== null
      ? requestedTask
      : selectedTaskId !== null && ids.has(selectedTaskId)
        ? selectedTaskId
        : tasks.data.items[0]?.task_id ?? null;
    if (next !== selectedTaskId) setSelectedTaskId(next);
  }, [tasks.data, requestedTask, selectedTaskId]);

  const selected = tasks.data?.items.find((task) => task.task_id === selectedTaskId) ?? null;

  function selectTask(taskId: string | null) {
    setSelectedTaskId(taskId);
    const next = new URLSearchParams(params);
    if (taskId) next.set("task", taskId);
    else next.delete("task");
    next.delete("plan");
    setParams(next, { replace: true });
  }

  function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const formElement = event.currentTarget;
    const form = new FormData(formElement);
    const body = {
      task_key: String(form.get("task_key")).trim(),
      name: String(form.get("task_name")).trim(),
      description: String(form.get("task_description")).trim(),
    };
    const key = operation.get(JSON.stringify(body));
    void action.perform(() => api.createTask(designId, body, key), ({ task }) => {
      operation.clear();
      formElement.reset();
      selectTask(task.task_id);
      tasks.refresh();
    });
  }

  return <section className="panel stack verification-task-panel" aria-labelledby="verification-task-heading">
    <div>
      <h2 id="verification-task-heading">Verification tasks</h2>
    </div>
    <Notice error={tasks.error || action.error} />
    <div className="row wrap">
      <label>Current task
        <select aria-label="Verification task" value={selectedTaskId ?? ""} onChange={(event) => selectTask(event.target.value || null)}>
          <option value="">Select a task</option>
          {tasks.data?.items.map((task) => <option key={task.task_id} value={task.task_id}>
            {task.name} ({task.task_key}) · {task.status}
          </option>)}
        </select>
      </label>
      <button type="button" disabled={tasks.loading} onClick={tasks.refresh}>Refresh tasks</button>
    </div>
    {requestedTask !== null && tasks.data && !selected ? <p role="alert">The requested task is unavailable in this design.</p> : null}
    {selected ? <TaskDetail
      key={selected.task_id}
      api={api}
      root={root}
      designId={designId}
      designTop={designTop}
      task={selected}
      canManage={canManage}
      requestedPlan={requestedPlan}
      onPlanSelected={(planId) => {
        const next = new URLSearchParams(params);
        if (planId) next.set("plan", planId);
        else next.delete("plan");
        setParams(next, { replace: true });
      }}
      onTaskChanged={() => tasks.refresh()}
    /> : <p>No verification task selected.</p>}
    {canManage ? <details>
      <summary>Create verification task</summary>
      <form className="stack" onSubmit={create}>
        <label>Task key <input name="task_key" required maxLength={64} pattern="[A-Za-z0-9][A-Za-z0-9._:-]{0,63}" /></label>
        <label>Task name <input name="task_name" required maxLength={128} /></label>
        <label>Description <textarea name="task_description" rows={3} maxLength={2000} /></label>
        <button type="submit" disabled={action.busy || tasks.loading}>Create task</button>
      </form>
    </details> : <p>Your role can view tasks and plans but cannot change them.</p>}
  </section>;
}

/** 设计级 Tasks 页复用这份详情：计划追加、配置历史、任务运行都走同一套 CAS 与幂等规则。 */
export function TaskDetail({ api, root, designId, designTop, task, canManage, requestedPlan, onPlanSelected, onTaskChanged }: {
  api: WorkspaceClient;
  root: string;
  designId: string;
  designTop: string;
  task: VerificationTaskView;
  canManage: boolean;
  requestedPlan: string | null;
  onPlanSelected: (planId: string | null) => void;
  onTaskChanged: () => void;
}) {
  const plans = useAbortableLoad((signal) => api.plans(task.task_id, signal), [api, task.task_id]);
  const runs = useAbortableLoad((signal) => api.taskRuns(task.task_id, signal), [api, task.task_id]);
  const profiles = useAbortableLoad((signal) => api.profiles(signal), [api]);
  const [selectedPlanId, setSelectedPlanId] = useState<string | null>(requestedPlan);
  const [currentTask, setCurrentTask] = useState(task);
  const [name, setName] = useState(task.name);
  const [description, setDescription] = useState(task.description);
  const [status, setStatus] = useState<VerificationTaskStatus>(task.status);
  const [conflict, setConflict] = useState(false);
  const [profileKey, setProfileKey] = useState("");
  const [resources, setResources] = useState<ResourceRequestV3 | null>(null);
  const [topModule, setTopModule] = useState(designTop);
  const [acceptClamp, setAcceptClamp] = useState(false);
  const [message, setMessage] = useState("");
  const [planStatus, setPlanStatus] = useState("");
  const action = useWriteAction();
  const operation = useOperationKey();

  useEffect(() => {
    setCurrentTask(task);
  }, [task]);

  useEffect(() => {
    if (conflict) return;
    setName(currentTask.name);
    setDescription(currentTask.description);
    setStatus(currentTask.status);
  }, [currentTask, conflict]);

  useEffect(() => {
    if (!plans.data) return;
    const ids = new Set(plans.data.items.map((plan) => plan.plan_version_id));
    const next = requestedPlan !== null
      ? requestedPlan
      : selectedPlanId !== null && ids.has(selectedPlanId)
        ? selectedPlanId
        : currentTask.latest_plan_version_id ?? plans.data.items[0]?.plan_version_id ?? null;
    if (next !== selectedPlanId) setSelectedPlanId(next);
  }, [plans.data, requestedPlan, selectedPlanId, currentTask.latest_plan_version_id]);

  const selectedPlan = plans.data?.items.find((plan) => plan.plan_version_id === selectedPlanId) ?? null;

  useEffect(() => {
    if (selectedPlan) {
      setProfileKey(planProfileId(selectedPlan));
      setResources({ ...selectedPlan.resources });
      setTopModule(selectedPlan.top_module ?? "");
      setAcceptClamp(selectedPlan.accept_clamp);
      return;
    }
    if (profiles.data) {
      const first = profiles.data.items[0];
      setProfileKey(first ? profileId(first) : "");
      setResources({ ...profiles.data.default_resources });
      setTopModule(designTop);
      setAcceptClamp(false);
    }
  }, [selectedPlan, profiles.data, designTop]);

  const workflow = profiles.data?.items.find((item) => profileId(item) === profileKey) ?? null;
  const limits = resources ?? profiles.data?.default_resources ?? null;

  function updateTask(nextStatus: VerificationTaskStatus) {
    if (!currentTask || conflict) return;
    const body = { name: name.trim(), description: description.trim(), status: nextStatus };
    void action.perform(() => api.updateTask(designId, currentTask.task_id, currentTask.version, body), (updated) => {
      setCurrentTask(updated);
      setName(updated.name);
      setDescription(updated.description);
      setStatus(updated.status);
      setConflict(false);
      onTaskChanged();
    }, (cause) => {
      if (cause instanceof ApiError && cause.status === 409) setConflict(true);
    });
  }

  function reloadTask() {
    void action.perform(() => api.task(designId, currentTask.task_id), (updated) => {
      setCurrentTask(updated);
      setName(updated.name);
      setDescription(updated.description);
      setStatus(updated.status);
      setConflict(false);
      onTaskChanged();
    });
  }

  function appendPlan(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!workflow || !limits || !canManage || currentTask.status !== "open") return;
    const body: VerificationPlanCreateRequest = { ...planBody(workflow, limits, topModule, acceptClamp), message: message.trim() };
    const key = operation.get(JSON.stringify(body));
    void action.perform(() => api.appendPlan(currentTask.task_id, body, key), ({ plan, created }) => {
      operation.clear();
      setSelectedPlanId(plan.plan_version_id);
      onPlanSelected(plan.plan_version_id);
      setMessage("");
      setPlanStatus(created ? `Created Plan v${plan.version}.` : `Reused identical Plan v${plan.version}.`);
      plans.refresh();
      runs.refresh();
      onTaskChanged();
    });
  }

  function updateResource(field: keyof ResourceRequestV3, value: number) {
    if (!limits) return;
    setResources({ ...limits, [field]: value });
  }

  const runHref = `${root}/designs/${designId}/run?task=${encodeURIComponent(currentTask.task_id)}${selectedPlan ? `&plan=${encodeURIComponent(selectedPlan.plan_version_id)}` : ""}`;

  return <div className="verification-task-detail tasks-workbench">
    <div className="tasks-detail-meta">
      <span className={`task-status task-status-${currentTask.status}`}>{currentTask.status}</span>
      <code>{currentTask.task_key}</code>
      <span>Task v{currentTask.version}</span>
      <span>{currentTask.run_count} runs</span>
      {currentTask.latest_plan_version ? <span>Plan v{currentTask.latest_plan_version}</span> : null}
    </div>
    <details className="tasks-details"><summary>Task identifiers</summary>
      <dl><dt>Task ID</dt><dd><code>{currentTask.task_id}</code></dd>
        <dt>Checksum</dt><dd><code>{currentTask.checksum}</code></dd></dl>
    </details>
    <Notice error={action.error} />
    {conflict ? <div role="alert" className="panel stack">
      <strong>Task ETag conflict</strong>
      <p>Your edits were kept. Reload the server task before retrying; nothing was overwritten automatically.</p>
      <button type="button" disabled={action.busy} onClick={reloadTask}>Reload task</button>
    </div> : null}
    {canManage ? <details className="tasks-details"><summary>Edit task</summary><form className="tasks-form" onSubmit={(event) => { event.preventDefault(); updateTask(status); }}>
      <label>Task name <input required maxLength={128} value={name} onChange={(event) => setName(event.target.value)} /></label>
      <label>Task description <textarea rows={3} maxLength={2000} value={description} onChange={(event) => setDescription(event.target.value)} /></label>
      <label>Task status
        <select value={status} onChange={(event) => setStatus(event.target.value as VerificationTaskStatus)}>
          <option value="open">open</option><option value="archived">archived</option>
        </select>
      </label>
      <div className="row wrap">
        <button type="submit" disabled={action.busy || conflict || !name.trim()}>Save task changes</button>
        {currentTask.status === "open" ? <button type="button" disabled={action.busy || conflict} onClick={() => updateTask("archived")}>Archive task</button> : null}
      </div>
    </form></details> : currentTask.description ? <p>{currentTask.description}</p> : null}

    <section className="tasks-detail-section" aria-labelledby="plan-version-heading">
      <h3 id="plan-version-heading">Plan versions</h3>
      <Notice error={plans.error} />
      {plans.data?.items.length ? <div className="tasks-plan-list">
        {plans.data.items.map((plan) => <button type="button" className="tasks-plan-row" key={plan.plan_version_id}
          aria-label={`Plan v${plan.version} · ${planProfileId(plan)} · ${formatResources(plan.resources)} · ${plan.top_module || "Revision top"}`}
          aria-pressed={plan.plan_version_id === selectedPlanId} onClick={() => {
            setSelectedPlanId(plan.plan_version_id);
            onPlanSelected(plan.plan_version_id);
          }}><strong>Plan v{plan.version}</strong><span>{planProfileId(plan)}</span>
          <span>{formatResources(plan.resources)}</span><span>{plan.top_module || "Revision top"}</span>
        </button>)}
      </div> : <p className="muted">No plan versions</p>}
      {selectedPlan ? <details className="tasks-details"><summary>Plan v{selectedPlan.version} details</summary>
        <dl><dt>Plan ID</dt><dd><code>{selectedPlan.plan_version_id}</code></dd>
          <dt>Checksum</dt><dd><code>{selectedPlan.checksum}</code></dd>
          <dt>Message</dt><dd>{selectedPlan.message || "—"}</dd>
          <dt>Resource limits</dt><dd>{selectedPlan.accept_clamp ? "Accepted" : "Not accepted"}</dd>
        </dl>
      </details> : null}
      {requestedPlan !== null && plans.data && !selectedPlan ? <p role="alert">The requested Plan version is unavailable in this task.</p> : null}
      {canManage && currentTask.status === "open" ? <details className="tasks-details"><summary>New plan version</summary><form className="tasks-form" onSubmit={appendPlan}>
        <Notice error={profiles.error} />
        <label>Workflow profile
          <select required value={profileKey} onChange={(event) => setProfileKey(event.target.value)}>
            {!profiles.data?.items.length ? <option value="">No approved workflow</option> : null}
            {profiles.data?.items.map((item) => <option key={profileId(item)} value={profileId(item)}>{profileId(item)}</option>)}
          </select>
        </label>
        {limits ? <div className="row wrap">
          <label>CPUs <input type="number" min={1} max={8} step={1} required value={limits.cpus}
            onChange={(event) => updateResource("cpus", event.target.valueAsNumber)} /></label>
          <label>Memory (MiB) <input type="number" min={512} max={16384} step={1} required value={limits.memory_mib}
            onChange={(event) => updateResource("memory_mib", event.target.valueAsNumber)} /></label>
          <label>Timeout (seconds) <input type="number" min={30} max={3600} step={1} required value={limits.timeout_s}
            onChange={(event) => updateResource("timeout_s", event.target.valueAsNumber)} /></label>
        </div> : null}
        <label>Top module override <input maxLength={128} pattern="[A-Za-z_][A-Za-z0-9_$]{0,127}" value={topModule}
          onChange={(event) => setTopModule(event.target.value)} placeholder="Blank uses the revision top" /></label>
        <label><input type="checkbox" checked={acceptClamp} onChange={(event) => setAcceptClamp(event.target.checked)} /> Accept server resource limits</label>
        <label>Plan message <input maxLength={500} value={message} onChange={(event) => setMessage(event.target.value)} /></label>
        <button type="submit" disabled={action.busy || !workflow || !limits}>Create plan version</button>
        <p role="status">{planStatus}</p>
      </form></details> : null}
    </section>

    <section className="tasks-detail-section" aria-labelledby="task-run-heading">
      <h3 id="task-run-heading">Task runs</h3>
      {currentTask.latest_run_id ? <p>Latest run <Link to={`${root}/runs/${currentTask.latest_run_id}`}>{currentTask.latest_run_id}</Link>
        {" · "}{currentTask.latest_run_state ?? "state unavailable"}</p> : null}
      <Notice error={runs.error} />
      {runs.data?.length ? <ul className="plain-list">{runs.data.map((run) => <li key={run.run_id}>
        <Link to={`${root}/runs/${run.run_id}`}>{run.run_id}</Link> · {run.state}
        {run.verification_plan_version ? ` · Plan v${run.verification_plan_version}` : ""}
        {" · "}Revision <Link to={`${root}/designs/${designId}/run?revision=${encodeURIComponent(run.design_revision_id)}`}>{run.design_revision_id}</Link>
      </li>)}</ul> : <p>No runs for this task.</p>}
      {canManage && currentTask.status === "open" && selectedPlan ? <Link to={runHref}>New run from this task and Plan v{selectedPlan.version}</Link> : null}
    </section>
  </div>;
}
