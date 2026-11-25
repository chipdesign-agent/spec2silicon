/**
 * 控制台首页：先回答「现在该做什么」，再给可以核对的事实。
 *
 * 工作入口与需要关注的运行放在最前；服务健康细节挪到最后，
 * 避免把「服务还活着」当成首页的主要信息。
 */
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";

import { useApi } from "../api/provider";
import type { HealthView, RunStatus } from "../api/types";
import { IsolationBanner } from "../components/IsolationBanner";
import { Panel } from "../components/Panel";
import { StatusBadge } from "../components/StatusBadge";
import { useRuns } from "../hooks/useRuns";
import { useDesigns } from "../hooks/useDesigns";
import { countsLine, relativeTime } from "../lib/consoleView";
import type { AsyncState } from "../hooks/useAbortableLoad";
import { errorMessage } from "../lib/errors";
import { elapsedSeconds, formatDurationSeconds, formatTimestamp } from "../lib/format";

const STAT_KEYS = [
  "total",
  "pending",
  "running",
  "passed",
  "failed",
  "blocked",
  "interrupted",
  "error",
] as const;

/** health 的计数用小写 key，运行状态是大写；链接到列表筛选时按后者写。 */
const ATTENTION: readonly { key: string; label: string; status: RunStatus }[] = [
  { key: "failed", label: "failed", status: "FAILED" },
  { key: "blocked", label: "blocked", status: "BLOCKED" },
  { key: "interrupted", label: "interrupted", status: "INTERRUPTED" },
  { key: "error", label: "error", status: "ERROR" },
];

interface DashboardPageProps {
  health: AsyncState<HealthView>;
}

/** 探活状态只来自服务端实际探测；字段缺失表示未探测，不能画成成功。 */
function availability(available: boolean | undefined): { tone: string; label: string } {
  if (available === true) {
    return { tone: "ok", label: "reachable" };
  }
  if (available === false) {
    return { tone: "bad", label: "unreachable" };
  }
  return { tone: "muted", label: "not probed" };
}

function StoragePanel({ storage }: { storage: HealthView["storage"] }) {
  if (!storage) {
    return (
      <Panel title="Storage" hint="Where this instance keeps artifact bytes and metadata.">
        <p className="muted">This service build does not report its storage composition.</p>
      </Panel>
    );
  }

  const remote = storage.byte_authority === "minio";
  const minio = storage.minio;
  const mysql = storage.mysql;
  const minioState = availability(minio?.available);
  const mysqlState = availability(mysql?.available);

  // 只展示构成与结论：地址、库名、桶名、错误原文由服务端脱敏后不再下发。
  return (
    <Panel
      title="Storage"
      hint="Bytes and metadata have separate authorities. In remote mode the local directory is a deletable cache, not the record."
    >
      <dl className="kv">
        <dt>Mode</dt>
        <dd>{remote ? "object storage + database index" : "local directory only"}</dd>
        <dt>Bytes authority</dt>
        <dd>{remote ? "object storage" : "local directory"}</dd>
        <dt>Metadata authority</dt>
        <dd>{storage.meta_authority === "mysql" ? "database index" : "meta.json beside each version"}</dd>
        <dt>Local directory</dt>
        <dd>
          <span className="muted">
            {storage.local_role === "cache"
              ? "cache only — deleting it cannot lose authoritative bytes; missing files are refetched and re-verified on demand."
              : "authority — this instance has no object store behind it."}
          </span>
        </dd>
        <dt>Probe</dt>
        <dd>
          <span className={`badge badge-${storage.probe_ok ? "ok" : "bad"}`}>
            {storage.probe_ok ? "ok" : "failed"}
          </span>
        </dd>
        {minio ? (
          <>
            <dt>Object storage probe</dt>
            <dd>
              <span className={`badge badge-${minioState.tone}`}>{minioState.label}</span>{" "}
              <span className="muted">{minio.secure ? "TLS enabled" : "no TLS reported"}</span>
            </dd>
          </>
        ) : null}
        {mysql ? (
          <>
            <dt>Metadata probe</dt>
            <dd>
              <span className={`badge badge-${mysqlState.tone}`}>{mysqlState.label}</span>{" "}
              <span className="muted">
                {mysql.table_exists ? "metadata table present" : "metadata table missing"}
              </span>
            </dd>
          </>
        ) : null}
      </dl>
    </Panel>
  );
}

export function DashboardPage({ health }: DashboardPageProps) {
  const { client } = useApi();
  const runs = useRuns(client, 10);
  const data = health.data;
  const designs = useDesigns(client);
  const navigate = useNavigate();
  const [status, setStatus] = useState<RunStatus | "ALL">("ALL");

  if (!data) {
    return <div className="stack"><p className="muted">{health.loading ? "Loading service health…" : "Service status unavailable"}</p>
      {health.error ? <p className="inline-error">{errorMessage(health.error)}</p> : null}</div>;
  }

  const items = runs.data?.items ?? [];
  const active = items.filter((run) => run.status === "RUNNING" || run.status === "PENDING");
  const activeCount = (data.runs.running ?? 0) + (data.runs.pending ?? 0);
  const attention = ATTENTION.filter((entry) => (data.runs[entry.key] ?? 0) > 0);
  const visible = status === "ALL" ? items : items.filter((run) => run.status === status);
  const issues = [
    ...(health.error ? [errorMessage(health.error)] : []),
    ...(!["ok", "healthy"].includes(data.status.toLowerCase()) ? [`Service reports ${data.status}`] : []),
    ...(data.storage?.probe_ok === false ? ["Storage probe failed"] : []),
    ...(data.isolation.unsafe ? ["Sandbox unavailable: untrusted RTL is not isolated"] : []),
  ];
  const label = (design: string) => designs.data?.items.find((item) => item.design === design)?.display_name || design;

  return (
    <div className="stack">
      <section className="service-strip" aria-label="Service status">
        <span className={`badge badge-${issues.length ? "warn" : "ok"}`}>{issues.length ? "Needs attention" : "Service healthy"}</span>
        <span className="muted">{data.version}</span>
        {issues.length ? <details open><summary>Reasons ({issues.length})</summary><ul>{issues.map((issue) => <li key={issue}>{issue}</li>)}</ul></details> : null}
      </section>
      <Panel
        title="Where to start"
        hint="Choose a design, inspect execution, or find recorded evidence."
        actions={
          <button type="button" className="button" onClick={health.refresh}>
            Refresh
          </button>
        }
      >
        <div className="action-grid">
          <Link className="action-card" to="/runs/new">
            <span className="action-title">Start a run</span>
            <span className="muted">
              Select a design and review the request before submitting.
            </span>
          </Link>
          <Link className="action-card" to="/runs">
            <span className="action-title">Find a run</span>
            <span className="muted">
              Search execution records and compare two runs.
            </span>
          </Link>
          <Link className="action-card" to="/designs">
            <span className="action-title">Check the catalogue</span>
            <span className="muted">
              Browse registered designs, interfaces and validation assets.
            </span>
          </Link>
        </div>
        <p className="evidence-note">
          A queued run is not a passing run. PASS comes only from a real results.xml written by the
          simulation stage; formal, synthesis and backend results never stand in for it.
        </p>
      </Panel>

      {attention.length > 0 ? (
        <Panel
          title="Needs attention"
          hint="Recorded failures and blocked work; open the matching runs."
        >
          <ul className="stat-grid">
            {attention.map((entry) => (
              <li key={entry.key}>
                <Link className="stat-value" to={`/runs?status=${entry.status}`}>
                  {data.runs[entry.key] ?? 0}
                </Link>
                <span className="stat-label">{entry.label}</span>
                <span className="muted">{items.find((run) => run.status === entry.status)?.reason || "Reason not recorded in recent submissions"}</span>
              </li>
            ))}
          </ul>
        </Panel>
      ) : null}

      {activeCount > 0 ? (
        <Panel
          title="In flight"
          hint="Queued or running right now. Stage-level progress is not exposed by the service."
        >
          {runs.data === null ? (
            runs.error ? (
              <p className="inline-error">{errorMessage(runs.error)}</p>
            ) : (
              <p className="muted">Loading the latest submissions…</p>
            )
          ) : active.length === 0 ? (
            <p className="muted">
              {activeCount} run{activeCount === 1 ? " is" : "s are"} queued or running, but none of
              them is among the latest 10 submissions. Open <Link to="/runs">Runs</Link> to find
              them.
            </p>
          ) : (
            <ul className="plain-list">
              {active.map((run) => (
                <li key={run.run_id}>
                  <Link to={`/runs/${run.run_id}`} className="mono">
                    {label(run.design)} · {relativeTime(run.submitted_at)}
                  </Link>{" "}
                  <StatusBadge status={run.status} />
                </li>
              ))}
            </ul>
          )}
        </Panel>
      ) : null}

      <Panel
        title="Recent runs"
        hint="Latest 10 submissions recorded by this instance."
        actions={
          <div className="row">
            <Link className="link-button" to="/runs">
              All runs
            </Link>
            <button type="button" className="button" onClick={runs.refresh} disabled={runs.loading}>
              {runs.loading ? "Loading…" : "Refresh"}
            </button>
          </div>
        }
      >
        <nav className="row status-filters" aria-label="Recent run status">
          <button type="button" className="chip-label" aria-pressed={status === "ALL"} onClick={() => setStatus("ALL")}>All ({data.runs.total ?? items.length})</button>
          {STAT_KEYS.filter((key) => key !== "total" && data.runs[key] !== undefined).map((key) => <button key={key} type="button" className="chip-label"
            aria-pressed={status === key.toUpperCase()} onClick={() => setStatus(key.toUpperCase() as RunStatus)}>{key} ({data.runs[key]})</button>)}
        </nav>
        {runs.error ? <p className="inline-error">{errorMessage(runs.error)}</p> : null}
        {!runs.error && runs.data && items.length === 0 ? (
          <p className="muted">
            No runs yet. Start one from <Link to="/runs/new">New run</Link>.
          </p>
        ) : null}
        {items.length > 0 ? (
          <div className="table-scroll">
            <table className="table">
              <thead>
                <tr>
                  <th>Run</th>
                  <th>Status</th>
                  <th>Submitted</th>
                  <th>Duration</th>
                  <th>Counts</th>
                </tr>
              </thead>
              <tbody>
                {visible.map((run) => {
                  const duration = elapsedSeconds(run.started_at ?? run.submitted_at, run.finished_at);
                  return (
                    <tr key={run.run_id} className="clickable-row" tabIndex={0}
                      onClick={(event) => { if (!(event.target as HTMLElement).closest("a,button")) navigate(`/runs/${encodeURIComponent(run.run_id)}`); }}
                      onKeyDown={(event) => { if (event.key === "Enter" && event.target === event.currentTarget) navigate(`/runs/${encodeURIComponent(run.run_id)}`); }}>
                      <td className="mono">
                        <Link to={`/runs/${encodeURIComponent(run.run_id)}`} title={run.run_id}>{label(run.design)} · {items.indexOf(run) + 1}</Link>
                      </td>
                      <td>
                        <StatusBadge status={run.status} />
                      </td>
                      <td title={formatTimestamp(run.submitted_at)}>{relativeTime(run.submitted_at)}</td>
                      <td>{duration === null ? "—" : formatDurationSeconds(duration)}</td>
                      <td className="muted counts-line">{countsLine(run.counts)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        ) : null}
      </Panel>

      <details className="system-state"><summary>System status · {issues.length ? "needs attention" : "normal"}
        {data.isolation.resources?.profile ? ` · default ${data.isolation.resources.profile}` : ""} · {data.version}</summary>
      <Panel title="Isolation" hint="Untrusted RTL must run inside the sandbox.">
        <IsolationBanner isolation={data.isolation} />
      </Panel>
      <StoragePanel storage={data.storage} />
      <Panel title="Service">
        <dl className="kv">
          <dt>Version</dt>
          <dd className="mono">{data.version}</dd>
          <dt>Auth</dt>
          <dd>{data.auth === "token" ? "Bearer token required" : "Open (no token)"}</dd>
          <dt>State backend</dt>
          <dd className="mono">
            {data.state.backend}
            {data.state.profile ? ` · ${data.state.profile}` : ""}
          </dd>
          <dt>Schema version</dt>
          <dd>{data.state.schema_version ?? "n/a"}</dd>
          <dt>Designs</dt>
          <dd>
            {data.designs.length} registered · <Link to="/designs">open catalogue</Link>
          </dd>
        </dl>
      </Panel></details>
    </div>
  );
}
