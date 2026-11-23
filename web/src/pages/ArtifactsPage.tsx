/**
 * 跨 run 产物检索：按名称 / 文件名 / checksum 子串与 kind 过滤。
 *
 * 服务端没有全局二级索引，只扫描最近 N 个 run；界面把扫描窗口与截断情况
 * 原样写出来，不把"取前 N 条"说成全量搜索。下载仍走单 run 的 Artifact 路由。
 */
import { useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { ApiError, type ApiClient } from "../api/client";
import { useApi } from "../api/provider";
import type { ArtifactKind, ArtifactSearchItem } from "../api/types";
import { DownloadButton } from "../components/DownloadButton";
import { Panel } from "../components/Panel";
import { StatusBadge } from "../components/StatusBadge";
import { useAbortableLoad } from "../hooks/useAbortableLoad";
import { errorMessage } from "../lib/errors";
import { formatBytes, formatTimestamp, shortChecksum } from "../lib/format";

const KINDS: readonly ArtifactKind[] = [
  "SPEC",
  "RTL",
  "TESTBENCH",
  "REFERENCE_MODEL",
  "RESULTS_XML",
  "LOG",
  "WAVEFORM",
  "COVERAGE",
  "FORMAL",
  "BACKEND",
  "MUTATION",
  "REPORT",
  "ENVIRONMENT",
];

const WINDOWS = [20, 50, 100, 200] as const;
const DEFAULT_WINDOW = 50;

function parseKind(raw: string | null): ArtifactKind | null {
  return KINDS.includes(raw as ArtifactKind) ? (raw as ArtifactKind) : null;
}

function parseWindow(raw: string | null, fallback: number): number {
  const value = Number(raw ?? fallback);
  return (WINDOWS as readonly number[]).includes(value) ? value : fallback;
}

function ResultRow({ client, item }: { client: ApiClient; item: ArtifactSearchItem }) {
  return (
    <tr>
      <td className="mono">
        <Link to={`/runs/${item.run_id}?tab=artifacts`}>{item.name}</Link>
        <span className="muted"> v{item.version}</span>
      </td>
      <td>
        <span className="badge badge-info">{item.kind}</span>
      </td>
      <td className="mono">{item.filename}</td>
      <td>
        <StatusBadge status={item.run_status} />
      </td>
      <td className="mono">
        <Link to={`/runs/${item.run_id}`}>{item.run_id.slice(0, 12)}</Link>
      </td>
      <td>{item.design}</td>
      <td>{formatTimestamp(item.submitted_at)}</td>
      <td>{formatBytes(item.size_bytes)}</td>
      <td className="mono" title={item.checksum}>
        {shortChecksum(item.checksum)}
      </td>
      <td className="row-actions">
        <DownloadButton client={client} runId={item.run_id} artifact={item} label="Download" />
        <Link className="link-button" to={`/runs/${item.run_id}`}>
          Open run
        </Link>
      </td>
    </tr>
  );
}

export function ArtifactsPage() {
  const { client } = useApi();
  const [params, setParams] = useSearchParams();
  const query = params.get("q") ?? "";
  const kind = parseKind(params.get("kind"));
  const runs = parseWindow(params.get("runs"), DEFAULT_WINDOW);
  const limit = parseWindow(params.get("limit"), DEFAULT_WINDOW);
  const [draft, setDraft] = useState(query);

  const search = useAbortableLoad(
    (signal) => client.searchArtifacts({ q: query, kind, limit, runs }, signal),
    [client, query, kind, limit, runs],
  );

  // 存储构成来自 /v2/health；读不到就说明读不到，不假装是本地或远程。
  const health = useAbortableLoad((signal) => client.health(signal), [client]);
  const storage = health.data?.storage;

  const update = (patch: Record<string, string | null>) => {
    const next = new URLSearchParams(params);
    for (const [key, value] of Object.entries(patch)) {
      if (value === null || value === "") {
        next.delete(key);
      } else {
        next.set(key, value);
      }
    }
    setParams(next, { replace: true });
  };

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    update({ q: draft.trim() });
  };

  const data = search.error || search.loading ? null : search.data;
  const endpointMissing = search.error instanceof ApiError && search.error.status === 404;

  return (
    <Panel
      title="Artifacts"
      hint="Artifact metadata across runs. The service scans the newest N runs only; there is no global artifact index."
      actions={
        <button type="button" className="button" onClick={search.refresh} disabled={search.loading}>
          {search.loading ? "Searching…" : "Refresh"}
        </button>
      }
    >
      <p className="muted">
        Storage: bytes in {storage?.byte_authority === "minio"
          ? `MinIO (${storage.minio ? `${storage.minio.endpoint}/${storage.minio.bucket}` : "bucket not reported"})`
          : storage
            ? "the local directory (no object store configured)"
            : "unknown — /v2/health could not be read"};
        metadata in {storage?.meta_authority === "mysql" ? "MySQL" : storage ? "meta.json" : "unknown"}
        {storage?.local_role === "cache" ? " · local copies are a deletable cache." : "."}
      </p>

      <form className="row toolbar" onSubmit={onSubmit}>
        <label className="grow">
          Query{" "}
          <input
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            placeholder="artifact name, filename or checksum"
            aria-label="Search artifacts"
            maxLength={128}
          />
        </label>
        <label>
          Kind{" "}
          <select
            value={kind ?? "ALL"}
            onChange={(event) =>
              update({ kind: event.target.value === "ALL" ? null : event.target.value })
            }
          >
            <option value="ALL">ALL</option>
            {KINDS.map((value) => (
              <option key={value} value={value}>
                {value}
              </option>
            ))}
          </select>
        </label>
        <label>
          Scan newest{" "}
          <select
            value={runs}
            onChange={(event) =>
              update({ runs: event.target.value === String(DEFAULT_WINDOW) ? null : event.target.value })
            }
          >
            {WINDOWS.map((value) => (
              <option key={value} value={value}>
                {value} runs
              </option>
            ))}
          </select>
        </label>
        <label>
          Limit{" "}
          <select value={limit} onChange={(event) => update({ limit: event.target.value })}>
            {WINDOWS.map((value) => (
              <option key={value} value={value}>
                {value} hits
              </option>
            ))}
          </select>
        </label>
        <button type="submit" className="button" disabled={search.loading}>
          Search
        </button>
        {query || kind ? (
          <button
            type="button"
            className="link-button"
            onClick={() => {
              setDraft("");
              update({ q: null, kind: null });
            }}
          >
            Clear filters
          </button>
        ) : null}
      </form>

      <p className="muted">
        Matching is a case-insensitive substring over artifact name, filename and checksum. Only
        metadata is searched; file contents are never opened.
      </p>

      {search.error ? <p className="inline-error">{endpointMissing ?
        "The artifact search endpoint is missing. Upgrade the backend; this is not an empty artifact result and no service will be restarted automatically." : errorMessage(search.error)}</p> : null}

      {data ? (
        <>
          <p className="muted">
            {data.total} match{data.total === 1 ? "" : "es"} in the newest {data.scanned_runs} run
            {data.scanned_runs === 1 ? "" : "s"} (scan window {data.scanned_limit}).
          </p>
          {data.truncated ? (
            <p className="verdict-warning">
              Partial result: showing {data.items.length} of {data.total} matches. Older runs were
              not scanned, or the hit limit cut the list short.
            </p>
          ) : null}
          {data.items.length === 0 ? (
            <p className="muted">
              No artifact matches. Widen the scan window, or open a run and browse its artifacts
              tab.
            </p>
          ) : (
            <div className="table-scroll">
              <table className="table">
                <thead>
                  <tr>
                    <th>Artifact</th>
                    <th>Kind</th>
                    <th>Filename</th>
                    <th>Run status</th>
                    <th>Run</th>
                    <th>Design</th>
                    <th>Submitted</th>
                    <th>Size</th>
                    <th>Checksum</th>
                    <th>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {data.items.map((item) => (
                    <ResultRow
                      key={`${item.run_id}:${item.name}:${item.version}`}
                      client={client}
                      item={item}
                    />
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      ) : search.loading ? (
        <p className="muted">Searching artifacts…</p>
      ) : null}
    </Panel>
  );
}
