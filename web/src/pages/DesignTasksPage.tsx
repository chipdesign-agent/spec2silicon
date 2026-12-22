/**
 * UD/tasks 与 UD/tasks/:taskId：设计级 Verification Task 上下文。
 *
 * Task 是长期容器，不是结论：页面上任何状态（open / archived）都不能被读成验证 verdict，
 * 结论只来自固定 Run 的真实证据。计划版本只追加，因此这里没有「编辑计划」入口。
 */
import { useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { ApiError } from "../api/shared";
import type { VerificationTaskView, WorkspaceClient } from "../api/workspace";
import { CapabilityNotice } from "../components/CapabilityNotice";
import { DesignShell } from "../components/design/DesignShell";
import { TaskDetail } from "../components/VerificationTaskPanel";
import { useAbortableLoad } from "../hooks/useAbortableLoad";
import { useAction } from "../hooks/useAction";
import { useOperationKey } from "../hooks/useOperationKey";
import { useT } from "../i18n/I18nContext";
import "./TasksWorkbench.css";

interface PageProps {
  api: WorkspaceClient;
  root: string;
  designId: string;
  canManage: boolean;
}

/** 设计基本信息：外壳标题与 TaskDetail 的默认 top module 都取自这里。 */
function useDesignContext(api: WorkspaceClient, designId: string) {
  return useAbortableLoad((signal) => api.design(designId, signal), [api, designId]);
}

function TaskRow({ root, designId, task }: {
  root: string; designId: string; task: VerificationTaskView;
}) {
  const href = `${root}/designs/${encodeURIComponent(designId)}/tasks/${encodeURIComponent(task.task_id)}`;
  return <tr>
    <td><Link to={href}>{task.name}</Link><small><code>{task.task_key}</code></small></td>
    <td><span className={`task-status task-status-${task.status}`}>{task.status}</span></td>
    <td>v{task.version}</td>
    <td>{task.latest_plan_version ? <Link to={`${href}?plan=${encodeURIComponent(String(task.latest_plan_version_id))}`}>
      v{task.latest_plan_version}</Link> : "none"}</td>
    <td>{task.run_count}</td>
    <td>{task.latest_run_id ? <Link to={`${root}/runs/${encodeURIComponent(task.latest_run_id)}`}>
      <code>{task.latest_run_id}</code></Link> : "no run"}{task.latest_run_state ? ` · ${task.latest_run_state}` : ""}</td>
    <td>{new Date(task.updated_at).toLocaleString()}</td>
  </tr>;
}

export function DesignTasksPage({ api, root, designId, canManage }: PageProps) {
  const t = useT();
  const [params, setParams] = useSearchParams();
  const [creating, setCreating] = useState(() => params.get("create") === "1");
  const design = useDesignContext(api, designId);
  const tasks = useAbortableLoad((signal) => api.tasks(designId, true, signal), [api, designId]);
  const action = useAction();
  const key = useOperationKey();
  const [created, setCreated] = useState("");

  function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    const body = {
      task_key: String(data.get("task_key")).trim(),
      name: String(data.get("task_name")).trim(),
      description: String(data.get("task_description")).trim(),
    };
    void action.perform(() => api.createTask(designId, body, key.get(JSON.stringify(body))), (result) => {
      key.clear();
      form.reset();
      setCreating(false);
      if (params.has("create")) {
        const next = new URLSearchParams(params);
        next.delete("create");
        setParams(next, { replace: true });
      }
      setCreated(`Created task ${result.task.name} (${result.task.task_key}).`);
      tasks.refresh();
    });
  }

  if (design.error) {
    return <DesignShell root={root} designId={designId} current="tasks" eyebrow="Design" title="Tasks"
      designError={design.error}
      compact>
      <CapabilityNotice error={design.error} onRetry={design.refresh} capability="Design" />
    </DesignShell>;
  }
  const detail = design.data;
  return <DesignShell root={root} designId={designId} current="tasks" eyebrow="Design" title="Tasks"
    compact
    tabContext={detail?.display_name ?? designId}
    actions={<div className="tasks-actions">{canManage ? <Link className="button button-primary"
      to={`${root}/designs/${encodeURIComponent(designId)}/verify`}>{t("tasks.runVerification")}</Link> : null}
      <button type="button" className="button" onClick={() => { tasks.refresh(); setCreated(""); }}
      aria-label="Refresh tasks" disabled={tasks.loading}>Refresh</button>
      {canManage ? <button type="button" className="button" onClick={() => {
        setCreating(!creating);
        if (creating && params.has("create")) {
          const next = new URLSearchParams(params);
          next.delete("create");
          setParams(next, { replace: true });
        }
      }}>
        {creating ? "Cancel" : "New task"}</button> : null}</div>}>
    <CapabilityNotice error={design.error} capability="Design" />
    <CapabilityNotice error={tasks.error || action.error} onRetry={tasks.refresh} capability="Verification tasks" />
    {tasks.loading && !tasks.data ? <p role="status">Loading tasks…</p> : null}
    {created ? <p role="status">{created}</p> : null}
    {!tasks.error && tasks.data ? (tasks.data.items.length ? <div className="table-scroll tasks-table-wrap">
      <table className="data-table tasks-table">
        <caption className="sr-only">Tasks in this design ({tasks.data.items.length} of {tasks.data.total})</caption>
        <thead><tr><th>Task</th><th>Status</th><th>Config</th><th>Latest plan</th><th>Runs</th><th>Latest run</th><th>Updated</th></tr></thead>
        <tbody>{tasks.data.items.map((task) => (
          <TaskRow key={task.task_id} root={root} designId={designId} task={task} />))}</tbody>
      </table>
    </div> : <section className="tasks-empty">No verification tasks</section>) : null}
    {tasks.data && tasks.data.total > tasks.data.items.length ? <p className="muted" role="status">
      Showing {tasks.data.items.length} of {tasks.data.total} tasks.</p> : null}
    {canManage && creating ? <section className="tasks-form-panel" aria-labelledby="create-task-heading">
      <h2 id="create-task-heading">Create verification task</h2>
      <form className="tasks-form" onSubmit={create}>
        <label className="field"><span>Task key</span>
          <input name="task_key" required maxLength={64} pattern="[A-Za-z0-9][A-Za-z0-9._:-]{0,63}" />
        </label>
        <label className="field"><span>Task name</span><input name="task_name" required maxLength={128} /></label>
        <label className="field"><span>Description</span>
          <textarea name="task_description" rows={3} maxLength={2000} />
        </label>
        <div><button type="submit" className="button button-primary" disabled={action.busy || tasks.loading}>
          Create task</button></div>
      </form>
    </section> : null}
  </DesignShell>;
}

export function DesignTaskDetailPage({ api, root, designId, taskId, canManage }: PageProps & { taskId: string }) {
  const [params, setParams] = useSearchParams();
  const design = useDesignContext(api, designId);
  const taskLoad = useAbortableLoad((signal) => api.task(designId, taskId, signal), [api, designId, taskId]);
  const requestedPlan = params.get("plan");
  const task = !taskLoad.error && taskLoad.data?.task_id === taskId && taskLoad.data.design_id === designId
    ? taskLoad.data : null;
  const missing = taskLoad.error instanceof ApiError && taskLoad.error.status === 404
    && ["NOT_FOUND", "RESOURCE_NOT_FOUND"].includes(taskLoad.error.code);

  if (design.error) {
    return <DesignShell root={root} designId={designId} current="tasks" eyebrow="Design" title="Task"
      designError={design.error}
      compact>
      <CapabilityNotice error={design.error} onRetry={design.refresh} capability="Design" />
    </DesignShell>;
  }
  const detail = design.data;
  return <DesignShell root={root} designId={designId} current="tasks" eyebrow="Design task"
    title={task ? task.name : "Task"}
    compact
    tabContext={detail?.display_name ?? designId}
    actions={<span className="row wrap">
      {/* 验证侧两个新页面：画布编辑已发布流程，预检页核对固定输入后再登记。 */}
      <Link className="button" to={`${root}/designs/${encodeURIComponent(designId)}/tasks/${encodeURIComponent(taskId)}/workflow`}>Workflow canvas</Link>
      <Link className="button" to={`${root}/designs/${encodeURIComponent(designId)}/tasks/${encodeURIComponent(taskId)}/verify`}>Verify preflight</Link>
      <Link className="button" to={`${root}/designs/${encodeURIComponent(designId)}/tasks`}>← All tasks</Link>
    </span>}>
    <CapabilityNotice error={design.error} capability="Design" />
    {missing ? <div role="alert">Task <code>{taskId}</code> is unavailable in this design.{" "}
      <button type="button" onClick={taskLoad.refresh}>Retry</button></div>
      : <CapabilityNotice error={taskLoad.error} onRetry={taskLoad.refresh} capability="Verification task" />}
    {taskLoad.loading && !task ? <p role="status">Loading task…</p> : null}
    {task && detail ? <TaskDetail
      key={task.task_id}
      api={api}
      root={root}
      designId={designId}
      designTop={detail.top_module}
      task={task}
      canManage={canManage}
      requestedPlan={requestedPlan}
      onPlanSelected={(planId) => {
        const next = new URLSearchParams(params);
        if (planId) next.set("plan", planId);
        else next.delete("plan");
        setParams(next, { replace: true });
      }}
      onTaskChanged={taskLoad.refresh}
    /> : null}
  </DesignShell>;
}
