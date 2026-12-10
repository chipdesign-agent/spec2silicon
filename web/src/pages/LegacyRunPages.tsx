/** 旧 Run 链接只通过管理员显式建立的 legacy scope 映射进入工作区。 */
import { useEffect, useMemo, useState } from "react";
import { Link, Navigate, useParams } from "react-router-dom";

import { createEnterpriseClient, type EnterpriseClient, type LegacyArtifactSummaryV3, type SpaceRefV3 } from "../api/enterprise";
import { useAbortableLoad } from "../hooks/useAbortableLoad";
import { useEnterpriseSession } from "../hooks/useEnterpriseSession";
import { errorMessage } from "../lib/errors";
import { triggerDownload } from "../lib/download";

type Resolution =
  | { kind: "mapped"; space: SpaceRefV3 }
  | { kind: "unmapped" | "ambiguous" }
  | { kind: "error"; error: unknown };

function workspaceHref(space: SpaceRefV3): string {
  return `/workspaces/${[space.tenant, space.project, space.workspace].map(encodeURIComponent).join("/")}`;
}

function MigrationNotice({ runId, kind }: { runId: string; kind: "unmapped" | "ambiguous" }) {
  return <main className="content stack">
    <h1>Historical run needs an explicit workspace mapping</h1>
    <p className="mono">{runId}</p>
    <p role="status">
      {kind === "ambiguous"
        ? "More than one authorized workspace claims this run. An administrator must resolve the mapping before it can be opened."
        : "No authorized workspace has an explicit mapping for this run. The run was not opened or guessed from its name."}
    </p>
    <div className="row wrap">
      <Link to="/projects">Choose a workspace</Link>
      <Link to="/settings/access">Open workspace mapping console</Link>
    </div>
  </main>;
}

export function LegacyRunRedirect({ client: supplied }: { client?: EnterpriseClient }) {
  const { runId = "" } = useParams();
  const client = useMemo(() => supplied ?? createEnterpriseClient(), [supplied]);
  const session = useEnterpriseSession(client);
  const [resolution, setResolution] = useState<Resolution | null>(null);

  useEffect(() => {
    if (session.loading || session.needsLogin || session.error !== null || session.data === null) {
      return;
    }
    let cancelled = false;
    setResolution(null);
    const spaces = session.spaces
      .filter((space) => space.project !== null && space.workspace !== null)
      .map((space) => ({ tenant: space.tenant, project: space.project!, workspace: space.workspace! }));
    void Promise.all(spaces.map(async (space) => ({
      space,
      mappings: (await client.legacyRuns(space)).items,
    }))).then((results) => {
      if (cancelled) return;
      const matches = results.filter((result) =>
        result.mappings.some((mapping) => mapping.legacy_run_id === runId));
      if (matches.length === 1) {
        setResolution({ kind: "mapped", space: matches[0]!.space });
      } else {
        setResolution({ kind: matches.length > 1 ? "ambiguous" : "unmapped" });
      }
    }).catch((error: unknown) => {
      if (!cancelled) setResolution({ kind: "error", error });
    });
    return () => { cancelled = true; };
  }, [client, runId, session.data, session.error, session.loading, session.needsLogin, session.spaces]);

  if (session.needsLogin) {
    return <main className="content stack">
      <h1>Sign in to open a historical run</h1>
      <p>The run can only be resolved inside workspaces authorized for your account.</p>
      <button type="button" className="button button-primary" onClick={() => session.login(`/runs/${encodeURIComponent(runId)}`)}>
        Sign in
      </button>
    </main>;
  }
  if (session.loading) return <main className="content"><p>Loading authorized workspaces…</p></main>;
  if (session.error !== null) {
    return <main className="content stack"><h1>Historical run is unavailable</h1>
      <p role="alert">{errorMessage(session.error)}</p><Link to="/workspaces">Choose a workspace</Link></main>;
  }
  if (resolution?.kind === "mapped") {
    return <Navigate to={`${workspaceHref(resolution.space)}/legacy-runs/${encodeURIComponent(runId)}`} replace />;
  }
  if (resolution?.kind === "unmapped" || resolution?.kind === "ambiguous") {
    return <MigrationNotice runId={runId} kind={resolution.kind} />;
  }
  if (resolution?.kind === "error") {
    return <main className="content stack"><h1>Historical run mapping could not be checked</h1>
      <p role="alert">{errorMessage(resolution.error)}</p><Link to="/workspaces">Choose a workspace</Link></main>;
  }
  return <main className="content"><p>Checking explicit historical run mappings…</p></main>;
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KiB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MiB`;
}

function statusTone(status: string): string {
  if (status === "PASSED") return "badge badge-ok";
  if (status === "FAILED" || status === "ERROR") return "badge badge-bad";
  if (status === "BLOCKED" || status === "INTERRUPTED") return "badge badge-warn";
  return "badge badge-info";
}

function ArtifactDownloadButton({ client, space, runId, artifact }: {
  client: EnterpriseClient;
  space: SpaceRefV3;
  runId: string;
  artifact: LegacyArtifactSummaryV3;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [downloaded, setDownloaded] = useState<string | null>(null);
  const onClick = async () => {
    setBusy(true);
    setError(null);
    setDownloaded(null);
    try {
      const file = await client.downloadLegacy(space, runId, artifact);
      triggerDownload(file.blob, file.filename);
      setDownloaded(file.filename);
    } catch (cause) {
      setError(errorMessage(cause));
    } finally {
      setBusy(false);
    }
  };
  return <span className="stack">
    <button type="button" className="button" onClick={() => void onClick()} disabled={busy}>
      {busy ? "Downloading…" : `Download ${artifact.filename}`}
    </button>
    {error ? <span role="alert">{error}</span> : null}
    {downloaded ? <span role="status">Downloaded {downloaded}</span> : null}
  </span>;
}

function ExportDownloadButton({ client, space, runId }: {
  client: EnterpriseClient;
  space: SpaceRefV3;
  runId: string;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [downloaded, setDownloaded] = useState<string | null>(null);
  const onClick = async () => {
    setBusy(true);
    setError(null);
    setDownloaded(null);
    try {
      const file = await client.downloadLegacyExport(space, runId);
      triggerDownload(file.blob, file.filename);
      setDownloaded(file.filename);
    } catch (cause) {
      setError(errorMessage(cause));
    } finally {
      setBusy(false);
    }
  };
  return <div className="stack">
    <button type="button" className="button" onClick={() => void onClick()} disabled={busy}>
      {busy ? "Downloading…" : "Download export package"}
    </button>
    {error ? <p role="alert">{error}</p> : null}
    {downloaded ? <p role="status">Downloaded {downloaded}</p> : null}
  </div>;
}

function MappedHistory({ client, space, runId }: {
  client: EnterpriseClient;
  space: SpaceRefV3;
  runId: string;
}) {
  const history = useAbortableLoad(
    (signal) => client.legacyRun(space, runId, signal),
    [client, space, runId],
  );
  if (history.loading) return <main className="content"><p>Loading historical run…</p></main>;
  if (history.error) return <main className="content stack"><h1>Historical run is unavailable</h1>
    <p role="alert">{errorMessage(history.error)}</p>
    <Link to={workspaceHref(space)}>Workspace overview</Link></main>;
  const detail = history.data;
  if (detail === null) return <main className="content"><p>Historical run is unavailable.</p></main>;
  const stages = detail.report?.stages ?? [];
  return <main className="content stack">
    <header className="stack">
      <div className="row wrap">
        <h1>Historical run</h1>
        <span className={statusTone(detail.status)}>{detail.status}</span>
      </div>
      <p className="mono">{detail.run_id}</p>
    </header>
    <dl className="kv">
      <dt>Design</dt><dd>{detail.design}</dd>
      <dt>Submitted</dt><dd>{detail.submitted_at}</dd>
      <dt>Provenance</dt><dd>{detail.provenance_status}</dd>
      {detail.archive_classification ? <><dt>Archive classification</dt><dd>{detail.archive_classification}</dd></> : null}
      {detail.counts ? <><dt>Counts</dt><dd>{detail.counts}</dd></> : null}
    </dl>
    {detail.reason ? <p role="status">{detail.reason}</p> : null}
    <section className="stack">
      <h2>Public artifacts</h2>
      {detail.artifacts.length === 0 ? <p className="muted">No public artifacts are available for this run.</p> :
        <table className="table">
          <thead><tr><th>Name</th><th>Version</th><th>Kind</th><th>Size</th><th>Download</th></tr></thead>
          <tbody>{detail.artifacts.map((artifact) => <tr key={`${artifact.name}:${artifact.version}`}>
            <td><span className="mono">{artifact.filename}</span></td>
            <td>v{artifact.version}</td>
            <td>{artifact.kind ?? "unknown"}</td>
            <td>{formatBytes(artifact.size_bytes)}</td>
            <td><ArtifactDownloadButton client={client} space={space} runId={runId} artifact={artifact} /></td>
          </tr>)}</tbody>
        </table>}
    </section>
    <section className="stack">
      <h2>Public report</h2>
      {detail.report === null ? <p className="muted">No public report is available for this run.</p> : <>
        <div className="row wrap">
          <span className={statusTone(detail.report.status ?? detail.status)}>{detail.report.status ?? detail.status}</span>
          {detail.report.simulation_status ? <span className="badge badge-muted">simulation: {detail.report.simulation_status}</span> : null}
          <span className="badge badge-muted">signoff: false</span>
        </div>
        {stages.length === 0 ? <p className="muted">The public report has no stage evidence.</p> :
          <table className="table table-compact">
            <thead><tr><th>Stage</th><th>Status</th><th>Attempt</th></tr></thead>
            <tbody>{stages.map((stage, index) => <tr key={`${stage.stage}:${index}`}>
              <td>{stage.stage}</td><td>{stage.status}</td><td>{stage.attempt ?? 0}</td>
            </tr>)}</tbody>
          </table>}
      </>}
    </section>
    <section className="stack">
      <h2>Original export package</h2>
      {detail.report_artifact === null ? <p className="muted">No public original export package is available for this run.</p> :
        <ExportDownloadButton client={client} space={space} runId={runId} />}
    </section>
    <div className="row wrap">
      <Link to={workspaceHref(space)}>Workspace overview</Link>
      <Link to="/enterprise">Enterprise mapping console</Link>
    </div>
  </main>;
}

/** 直接访问工作区 legacy 链接时再次校验映射，不能靠路由参数绕过 scope。 */
export function LegacyRunMapped({ client, space, runId }: {
  client: EnterpriseClient;
  space: SpaceRefV3;
  runId: string;
}) {
  const mappings = useAbortableLoad(async (signal) => {
    try {
      const result = await client.legacyRuns(space, signal);
      return { client, space, ok: true as const, result };
    } catch (error) {
      return { client, space, ok: false as const, error };
    }
  }, [client, space]);
  if (mappings.error) return <main className="content stack"><h1>Historical run is unavailable</h1>
    <p role="alert">{errorMessage(mappings.error)}</p></main>;
  const current = mappings.data?.client === client && mappings.data.space === space
    ? mappings.data
    : null;
  if (mappings.loading || current === null) {
    return <main className="content"><p>Checking historical run mapping…</p></main>;
  }
  if (!current.ok) return <main className="content stack"><h1>Historical run is unavailable</h1>
    <p role="alert">{errorMessage(current.error)}</p></main>;
  const mapped = current.result.items.some((mapping) => mapping.legacy_run_id === runId);
  if (!mapped) return <MigrationNotice runId={runId} kind="unmapped" />;
  return <MappedHistory key={runId} client={client} space={space} runId={runId} />;
}
