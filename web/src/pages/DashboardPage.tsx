/**
 * 控制台首页：先回答「现在该做什么」，再给可以核对的事实。
 *
 * 工作入口与需要关注的运行放在最前；服务健康细节挪到最后，
 * 避免把「服务还活着」当成首页的主要信息。
 */
import { Link } from "react-router-dom";

import { useApi } from "../api/provider";
import type { HealthView, RunStatus } from "../api/types";
import { IsolationBanner } from "../components/IsolationBanner";
import { Panel } from "../components/Panel";
import { StatusBadge } from "../components/StatusBadge";
import { useRuns } from "../hooks/useRuns";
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

  return (
    <Panel
      title="Storage"
      hint="Bytes and metadata have separate authorities. In remote mode the local directory is a deletable cache, not the record."
    >
      <dl className="kv">
        <dt>Bytes</dt>
        <dd>
          {remote ? (
            <>
              MinIO object storage
              {minio ? (
                <span className="mono"> · {minio.endpoint}/{minio.bucket}</span>
              ) : null}
            </>
          ) : (
            <>Local directory only — no object store is configured.</>
          )}
        </dd>
        <dt>Metadata</dt>
        <dd>
          {storage.meta_authority === "mysql" ? (
            <>
              MySQL index
              {mysql ? (
                <span className="mono">
                  {" "}
                  · {mysql.host}:{mysql.port}/{mysql.database}
                  {mysql.table ? ` · ${mysql.table}` : ""}
                </span>
              ) : null}
            </>
          ) : (
            <>meta.json stored beside each artifact version.</>
          )}
        </dd>
        <dt>Local directory</dt>
        <dd>
          <span className="mono">{storage.local_root ?? "not reported"}</span>{" "}
          <span className="muted">
            {storage.local_role === "cache"
              ? "cache only — deleting it cannot lose authoritative bytes; missing files are refetched and re-verified on demand."
              : "authority — this instance has no object store behind it."}
          </span>
        </dd>
        {minio ? (
          <>
            <dt>MinIO probe</dt>
            <dd>
              <span className={`badge badge-${minioState.tone}`}>{minioState.label}</span>{" "}
              <span className="muted">{minio.detail ?? "no detail reported"}</span>
            </dd>
          </>
        ) : null}
        {mysql ? (
          <>
            <dt>MySQL probe</dt>
            <dd>
              <span className={`badge badge-${mysqlState.tone}`}>{mysqlState.label}</span>{" "}
              <span className="muted">
                {mysql.table_exists === true
                  ? "metadata table present"
                  : mysql.table_exists === false
                    ? "metadata table missing"
                    : "table state not reported"}
                {mysql.detail ? ` · ${mysql.detail}` : ""}
              </span>
            </dd>
          </>
        ) : null}
        {storage.probe_error ? (
          <>
            <dt>Probe error</dt>
            <dd className="inline-error">{storage.probe_error}</dd>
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

  if (!data) {
    return <p className="muted">Loading service health…</p>;
  }

  const items = runs.data?.items ?? [];
  const active = items.filter((run) => run.status === "RUNNING" || run.status === "PENDING");
  const activeCount = (data.runs["RUNNING"] ?? 0) + (data.runs["PENDING"] ?? 0);
  const attention = ATTENTION.filter((entry) => (data.runs[entry.key] ?? 0) > 0);

  return (
    <div className="stack">
      <Panel
        title="Where to start"
        hint="One submission runs at a time. Isolation is decided by the server, never by the request."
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
              Pick a registered design, describe the behaviour, review the request, submit.
            </span>
          </Link>
          <Link className="action-card" to="/runs">
            <span className="action-title">Find a run</span>
            <span className="muted">
              Search and filter the loaded runs, save a view, compare two runs side by side.
            </span>
          </Link>
          <Link className="action-card" to="/designs">
            <span className="action-title">Check the catalogue</span>
            <span className="muted">
              Ports, clocks, formal tasks and the assets each design ships with.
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
          hint="Counts reported by /v2/health for this instance. Each opens the matching filter."
        >
          <ul className="stat-grid">
            {attention.map((entry) => (
              <li key={entry.key}>
                <Link className="stat-value" to={`/runs?status=${entry.status}`}>
                  {data.runs[entry.key] ?? 0}
                </Link>
                <span className="stat-label">{entry.label}</span>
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
                    {run.run_id}
                  </Link>{" "}
                  <StatusBadge status={run.status} /> <span className="muted">{run.design}</span>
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
                  <th>Design</th>
                  <th>Status</th>
                  <th>Submitted</th>
                  <th>Duration</th>
                  <th>Counts</th>
                </tr>
              </thead>
              <tbody>
                {items.map((run) => {
                  const duration = elapsedSeconds(run.started_at ?? run.submitted_at, run.finished_at);
                  return (
                    <tr key={run.run_id}>
                      <td className="mono">
                        <Link to={`/runs/${run.run_id}`}>{run.run_id.slice(0, 12)}</Link>
                      </td>
                      <td>{run.design}</td>
                      <td>
                        <StatusBadge status={run.status} />
                      </td>
                      <td>{formatTimestamp(run.submitted_at)}</td>
                      <td>{duration === null ? "—" : formatDurationSeconds(duration)}</td>
                      <td className="muted">{run.counts ?? "—"}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        ) : null}
      </Panel>

      <Panel title="Isolation" hint="Untrusted RTL must run inside the sandbox.">
        <IsolationBanner isolation={data.isolation} />
      </Panel>

      <Panel title="Run counts" hint="Every run recorded by this service instance, by status.">
        <ul className="stat-grid">
          {STAT_KEYS.map((key) => (
            <li key={key}>
              <span className="stat-value">{data.runs[key] ?? 0}</span>
              <span className="stat-label">{key}</span>
            </li>
          ))}
        </ul>
      </Panel>

      <StoragePanel storage={data.storage} />

      <Panel title="Service" hint="Read straight from /v2/health.">
        <dl className="kv">
          <dt>Version</dt>
          <dd className="mono">{data.version}</dd>
          <dt>Auth</dt>
          <dd>{data.auth === "token" ? "Bearer token required" : "Open (no token)"}</dd>
          <dt>State DB</dt>
          <dd className="mono">{data.state.path ?? "n/a"}</dd>
          <dt>Schema version</dt>
          <dd>{data.state.schema_version ?? "n/a"}</dd>
          <dt>Designs</dt>
          <dd>
            {data.designs.length} registered · <Link to="/designs">open catalogue</Link>
          </dd>
        </dl>
      </Panel>
    </div>
  );
}
