/**
 * UD/tasks 与 UD/tasks/:taskId：设计级 Verification Task 上下文。
 *
 * Task 是长期容器，不是结论：页面上任何状态（open / archived）都不能被读成验证 verdict，
 * 结论只来自固定 Run 的真实证据。计划版本只追加，因此这里没有「编辑计划」入口。
 */
import { useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";

import type { VerificationTaskView, WorkspaceClient } from "../api/workspace";
import { CapabilityNotice } from "../components/CapabilityNotice";
import { DesignShell } from "../components/design/DesignShell";
import { TaskDetail } from "../components/VerificationTaskPanel";
import { useAbortableLoad } from "../hooks/useAbortableLoad";
import { useAction } from "../hooks/useAction";
import { useOperationKey } from "../hooks/useOperationKey";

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

function ContextLine({ topModule, head }: { topModule: string; head: string | null }) {
  return <>top module <code>{topModule}</code> · head revision{" "}
    {head ? <code>{head}</code> : "none committed"} · Task status is never a verification verdict.</>;
}

function TaskRow({ root, designId, task }: {
  root: string; designId: string; task: VerificationTaskView;
}) {
  const href = `${root}/designs/${encodeURIComponent(designId)}/tasks/${encodeURIComponent(task.task_id)}`;
  return <tr>
    <td><Link to={href}>{task.name}</Link><small><code>{task.task_key}</code></small></td>
    <td>{task.status}</td>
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
      setCreated(`Created task ${result.task.name} (${result.task.task_key}).`);
      tasks.refresh();
    });
  }

  if (design.error) {
    return <DesignShell root={root} designId={designId} current="tasks" eyebrow="Design" title="Tasks"
      description="Verification tasks group immutable plans and runs.">
      <CapabilityNotice error={design.error} onRetry={design.refresh} capability="Design" />
    </DesignShell>;
  }
  const detail = design.data;
  return <DesignShell root={root} designId={designId} current="tasks" eyebrow="Design" title="Tasks"
    description="Verification tasks group immutable plans and runs."
    context={detail ? <ContextLine topModule={detail.top_module} head={detail.head_revision_id} /> : undefined}
    actions={<button type="button" className="button" onClick={() => { tasks.refresh(); setCreated(""); }}
      disabled={tasks.loading}>Refresh tasks</button>}>
    <CapabilityNotice error={design.error} capability="Design" />
    <CapabilityNotice error={tasks.error || action.error} onRetry={tasks.refresh} capability="Verification tasks" />
    {tasks.loading && !tasks.data ? <p role="status">Loading tasks…</p> : null}
    {created ? <p role="status">{created}</p> : null}
    {!tasks.error && tasks.data ? (tasks.data.items.length ? <div className="table-scroll">
      <table className="data-table">
        <caption>Tasks in this design ({tasks.data.items.length} of {tasks.data.total})</caption>
        <thead><tr><th>Task</th><th>Status</th><th>Config</th><th>Latest plan</th><th>Runs</th><th>Latest run</th><th>Updated</th></tr></thead>
        <tbody>{tasks.data.items.map((task) => (
          <TaskRow key={task.task_id} root={root} designId={designId} task={task} />))}</tbody>
      </table>
    </div> : <section className="panel empty-state stack"><h2>No verification task</h2>
      <p className="muted">Create a task to hold plan versions and runs for this design.</p></section>) : null}
    <p className="muted">The list reads at most 100 tasks for this design; archived tasks are included and marked.</p>
    {canManage ? <section className="panel stack" aria-labelledby="create-task-heading">
      <h2 id="create-task-heading">Create verification task</h2>
      <p className="muted">A new task starts without a plan. Append the first plan version on the task page.</p>
      <form className="stack" onSubmit={create}>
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
    </section> : <p className="muted">Your role can view tasks and plans but cannot change them.</p>}
  </DesignShell>;
}

export function DesignTaskDetailPage({ api, root, designId, taskId, canManage }: PageProps & { taskId: string }) {
  const [params, setParams] = useSearchParams();
  const design = useDesignContext(api, designId);
  const tasks = useAbortableLoad((signal) => api.tasks(designId, true, signal), [api, designId]);
  const requestedPlan = params.get("plan");
  const task = tasks.data?.items.find((item) => item.task_id === taskId) ?? null;

  if (design.error) {
    return <DesignShell root={root} designId={designId} current="tasks" eyebrow="Design" title="Task"
      description="Verification tasks group immutable plans and runs.">
      <CapabilityNotice error={design.error} onRetry={design.refresh} capability="Design" />
    </DesignShell>;
  }
  const detail = design.data;
  return <DesignShell root={root} designId={designId} current="tasks" eyebrow="Design task"
    title={task ? task.name : "Task"}
    description={task ? task.description || "No description." : "The requested task is unavailable in this design."}
    context={detail ? <ContextLine topModule={detail.top_module} head={detail.head_revision_id} /> : undefined}
    actions={<span className="row wrap">
      {/* 验证侧两个新页面：画布编辑已发布流程，预检页核对固定输入后再登记。 */}
      <Link className="button" to={`${root}/designs/${encodeURIComponent(designId)}/tasks/${encodeURIComponent(taskId)}/workflow`}>Workflow canvas</Link>
      <Link className="button" to={`${root}/designs/${encodeURIComponent(designId)}/tasks/${encodeURIComponent(taskId)}/verify`}>Verify preflight</Link>
      <Link className="button" to={`${root}/designs/${encodeURIComponent(designId)}/tasks`}>← All tasks</Link>
    </span>}>
    <CapabilityNotice error={design.error} capability="Design" />
    <CapabilityNotice error={tasks.error} onRetry={tasks.refresh} capability="Verification tasks" />
    {tasks.loading && !tasks.data ? <p role="status">Loading task…</p> : null}
    {!tasks.error && tasks.data && !task ? <p role="alert">
      Task <code>{taskId}</code> does not exist in this design. It may belong to another design.
    </p> : null}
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
      onTaskChanged={() => tasks.refresh()}
    /> : null}
  </DesignShell>;
}
