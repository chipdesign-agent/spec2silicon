/** 企业观测只读取已授权工作区的真实 Job；相关执行不替代当前 v2 报告证据。 */
import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { createEnterpriseClient, type EnterpriseClient, type JobViewV3, type SpaceRefV3 } from "../api/enterprise";
import { useAbortableLoad } from "../hooks/useAbortableLoad";
import { useEnterpriseSession } from "../hooks/useEnterpriseSession";
import { useRunEvents } from "../hooks/useRunEvents";
import { spaceKey, workspaceSpaces } from "../lib/canvasScope";
import { errorMessage } from "../lib/errors";
import { Panel } from "./Panel";
import { ResourcePanel } from "./ResourcePanel";

interface Props {
  runId?: string;
  requestedProfile?: string;
  onRunRefresh?: () => void;
  client?: EnterpriseClient;
}

function ManagedJob({ client, space, job, onRunRefresh }: {
  client: EnterpriseClient; space: SpaceRefV3; job: JobViewV3; onRunRefresh?: () => void;
}) {
  const executions = useAbortableLoad((signal) => client.jobExecutions(space, job.job_id, signal),
    [client, spaceKey(space), job.job_id]);
  const latest = executions.data?.slice().sort((a, b) => b.attempt - a.attempt
    || (b.started_at ?? "").localeCompare(a.started_at ?? ""))[0];
  // 事件端点接受 Job ID 或 Execution ID；不能把父级 base_run_id 当作执行 ID。
  const events = useRunEvents(client, space, latest?.execution_id ?? job.job_id, {
    terminal: job.state === "FINISHED",
  });
  const current = useAbortableLoad((signal) => client.job(space, job.job_id, signal),
    [client, spaceKey(space), job.job_id, events.latestSeq]);
  const record = current.data ?? job;
  const metrics = useAbortableLoad((signal) => latest
    ? client.executionMetrics(space, latest.execution_id, signal) : Promise.resolve(null),
    [client, spaceKey(space), latest?.execution_id, events.latestSeq]);
  useEffect(() => {
    if (!events.latestSeq) return;
    executions.refresh();
    onRunRefresh?.();
  }, [events.latestSeq, executions.refresh, onRunRefresh]);
  useEffect(() => {
    if (record.state === "FINISHED") return;
    const timer = window.setInterval(() => {
      current.refresh(); executions.refresh(); if (latest) metrics.refresh();
    }, 2000);
    return () => window.clearInterval(timer);
  }, [record.state, latest?.execution_id, current.refresh, executions.refresh, metrics.refresh]);
  return <div className="stack">
    <p className="counts-line"><strong>{record.state}</strong>{record.outcome ? ` · ${record.outcome}` : ""}
      {" · "}{record.reason || "Queue / outcome reason not recorded"}</p>
    <p className="muted">Approved for this job: {record.approved.cpus} CPU · {record.approved.memory_mib} MiB · {record.approved.timeout_s}s</p>
    <p className="muted">{events.degraded ? "Live events: polling fallback" : events.connected ? "Live events: SSE connected" : events.finished ? "Event stream complete" : "Connecting to live events…"}</p>
    {[current.error, executions.error, metrics.error].filter(Boolean).map((error, index) =>
      <p key={index} className="inline-error">{errorMessage(error)}</p>)}
    {events.error ? <p className="inline-error">{events.error}</p> : null}
    <details><summary>Actual managed resources</summary>
      <ResourcePanel metrics={metrics.data ?? null} loading={metrics.loading}
        onRefresh={metrics.refresh} />
    </details>
  </div>;
}

export function EnterpriseRunPanel({ runId, requestedProfile, onRunRefresh, client: injected }: Props) {
  const client = useMemo(() => injected ?? createEnterpriseClient(), [injected]);
  const session = useEnterpriseSession(client);
  const spaces = workspaceSpaces(session.spaces);
  const [selected, setSelected] = useState("");
  const space = spaces.find((item) => spaceKey(item) === selected) ?? spaces[0];
  return <Panel title={runId ? "Related managed execution" : "Enterprise queue"}>
    {requestedProfile ? <p>Requested workflow profile: {requestedProfile} (not observed resources)</p> : null}
    {session.loading && !session.data ? <p className="muted">Loading authorized workspaces…</p> : null}
    {session.needsLogin ? <p className="muted">An enterprise session is required. <Link to="/enterprise">Connection and sign-in</Link></p>
      : session.error ? <p className="inline-error">{errorMessage(session.error)}</p> : null}
    {space && !session.error ? <>
      <label>Workspace <select value={spaceKey(space)} onChange={(event) => setSelected(event.target.value)}>
        {spaces.map((item) => <option key={spaceKey(item)} value={spaceKey(item)}>{item.workspace}</option>)}
      </select></label>
      <WorkspaceQueue key={`${spaceKey(space)}:${runId ?? "queue"}`} client={client} space={space}
        runId={runId} onRunRefresh={onRunRefresh} />
    </> : session.data && !session.error ? <p className="muted">No authorized workspace is available.</p> : null}
  </Panel>;
}

function WorkspaceQueue({ client, space, runId, onRunRefresh }: {
  client: EnterpriseClient; space: SpaceRefV3; runId?: string; onRunRefresh?: () => void;
}) {
  const jobs = useAbortableLoad((signal) => client.jobs(space, 200, signal), [client, spaceKey(space)]);
  useEffect(() => {
    const timer = window.setInterval(jobs.refresh, 5000);
    return () => window.clearInterval(timer);
  }, [jobs.refresh]);
  const items = jobs.data?.items ?? [];
  const related = runId ? items.filter((job) => job.job_id === runId || job.base_run_id === runId) : [];
  const queued = items.filter((job) => job.state === "QUEUED");
  return <>
    {jobs.loading && !jobs.data ? <p className="muted">Loading managed jobs…</p> : null}
    {jobs.error ? <p className="inline-error">{errorMessage(jobs.error)}</p> : runId ? <>
      <p className="muted">These are separate managed executions explicitly linked by the recorded Job / base run ID. Their results do not replace this workflow's simulation evidence.</p>
      {!jobs.loading && !related.length ? <p className="muted">No related job in the latest 200 workspace submissions; no enterprise resources are inferred.</p> : null}
      {related.map((job) => <ManagedJob key={job.job_id} client={client} space={space} job={job} onRunRefresh={onRunRefresh} />)}
    </> : <>
      <p className="muted">{queued.length} queued in the latest 200 workspace jobs. This form submits a workflow, not a registered enterprise command.</p>
      <ul className="plain-list">{queued.slice(0, 5).map((job, index) => <li key={job.job_id}>
        Job {index + 1} · {job.reason || "Queue reason not recorded"} · Approved {job.approved.cpus} CPU / {job.approved.memory_mib} MiB
      </li>)}</ul>
    </>}
  </>;
}
