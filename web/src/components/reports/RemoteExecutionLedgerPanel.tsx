import { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";

import type { RemoteLedgerExecution, WorkspaceClient } from "../../api/workspace";
import { ApiError } from "../../api/shared";
import { ACTIVE_RUNS } from "../../api/workspace";
import "./RemoteExecutionLedgerPanel.css";

const OPEN_LEDGER_STATES = new Set(["submitted", "running", "collecting", "uncertain"]);

function tone(value: string): "good" | "warn" | "bad" | "" {
  const normalized = value.toLowerCase();
  if (["succeeded", "ok", "passed", "released"].includes(normalized)) return "good";
  if (["failed", "lost", "cancelled", "rejected", "expired"].includes(normalized)) return "bad";
  if (["submitted", "running", "collecting", "uncertain", "held"].includes(normalized)) return "warn";
  return "";
}

function stamp(value: string | null | undefined): string {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleString();
}

function short(value: string, width = 24): string {
  return value.length > width ? `${value.slice(0, width - 1)}…` : value;
}

function isOpen(item: RemoteLedgerExecution): boolean {
  return OPEN_LEDGER_STATES.has(item.state.toLowerCase());
}

function runDeliveryState(runState: string, manifestVersion: number | null, item: RemoteLedgerExecution) {
  if (runState === "PASSED" && manifestVersion !== null) {
    return { tone: "good", title: "Verified and published", detail: `Run passed · manifest v${manifestVersion} includes the validated simulation evidence.` };
  }
  if (["FAILED", "BLOCKED", "TIMEOUT", "CANCELED"].includes(runState)) {
    return { tone: "bad", title: `Run ${runState.toLowerCase()}`, detail: "Remote bridge status is not a simulation verdict. Review the Run stage and published evidence." };
  }
  const collected = item.receipts.some((receipt) => receipt.kind === "collect" && receipt.outcome === "ok" && receipt.evidence_digest);
  if (collected) return { tone: "warn", title: "Evidence collected", detail: "The remote result digest is recorded. Waiting for results.xml validation and Run publication." };
  return { tone: "warn", title: "Awaiting result evidence", detail: "The remote execution ledger does not report simulation PASS. That verdict is published only after results.xml validation." };
}

export function RemoteExecutionLedgerPanel({ api, runId, runState, manifestVersion, open, onClose }: {
  api: WorkspaceClient;
  runId: string;
  runState: string;
  manifestVersion: number | null;
  open: boolean;
  onClose: () => void;
}) {
  const [data, setData] = useState<Awaited<ReturnType<WorkspaceClient["remoteExecutionLedger"]>> | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [loading, setLoading] = useState(false);
  const [refreshKey, setRefreshKey] = useState(0);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const hasData = useRef(false);

  const shouldPoll = ACTIVE_RUNS.has(runState) || Boolean(data?.items.some(isOpen));
  const selected = useMemo(() => data?.items.find((item) => item.execution_id === selectedId)
    ?? data?.items.at(-1) ?? null, [data, selectedId]);

  useEffect(() => {
    if (!open) return;
    let disposed = false;
    let pending = false;
    let request: AbortController | null = null;
    const load = async () => {
      if (pending) return;
      pending = true;
      request = new AbortController();
      if (!hasData.current) setLoading(true);
      try {
        const result = await api.remoteExecutionLedger(runId, request.signal);
        if (!disposed) {
          hasData.current = true;
          setData(result);
          setError(null);
          setSelectedId((current) => current && result.items.some((item) => item.execution_id === current)
            ? current : result.items.at(-1)?.execution_id ?? null);
        }
      } catch (cause) {
        if (!disposed && !(cause instanceof DOMException && cause.name === "AbortError")) setError(cause);
      } finally {
        pending = false;
        if (!disposed) setLoading(false);
      }
    };
    void load();
    const timer = shouldPoll ? window.setInterval(() => { if (!document.hidden) void load(); }, 3000) : undefined;
    return () => {
      disposed = true;
      if (timer !== undefined) window.clearInterval(timer);
      request?.abort();
    };
  }, [api, runId, open, shouldPoll, refreshKey]);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (event: KeyboardEvent) => { if (event.key === "Escape") onClose(); };
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    window.addEventListener("keydown", onKeyDown);
    return () => {
      document.body.style.overflow = previousOverflow;
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [open, onClose]);

  if (!open || typeof document === "undefined") return null;
  const executions = data?.items ?? [];
  const receiptCount = executions.reduce((total, item) => total + item.receipts.length, 0);
  const delivery = selected ? runDeliveryState(runState, manifestVersion, selected) : null;
  const errorMessage = error instanceof ApiError ? error.message : error instanceof Error ? error.message : "Ledger refresh failed.";

  return createPortal(<div className="ledger-overlay" role="presentation" onMouseDown={(event) => {
    if (event.target === event.currentTarget) onClose();
  }}>
    <aside className="ledger-drawer" role="dialog" aria-modal="true" aria-labelledby="ledger-title">
      <header className="ledger-head">
        <div className="ledger-mark" aria-hidden="true"><span /></div>
        <div className="ledger-heading">
          <div className="ledger-eyebrow">RUN TELEMETRY <span>·</span> EXECUTION LEDGER</div>
          <h2 id="ledger-title">Remote execution</h2>
          <code title={runId}>{short(runId, 38)}</code>
        </div>
        <div className="ledger-head-actions">
          <span className={`ledger-live ${shouldPoll ? "is-live" : ""}`}><i />{shouldPoll ? "Live" : "Snapshot"}</span>
          <button type="button" className="ledger-icon-button" aria-label="Refresh ledger" title="Refresh" disabled={loading}
            onClick={() => setRefreshKey((value) => value + 1)}>↻</button>
          <button type="button" className="ledger-icon-button" aria-label="Close execution ledger" onClick={onClose}>×</button>
        </div>
      </header>

      <div className="ledger-scroll">
        <div className="ledger-overview">
          <div><span>EXECUTIONS</span><strong>{executions.length}</strong></div>
          <div><span>RECEIPTS</span><strong>{receiptCount}</strong></div>
          <div><span>LAST OBSERVED</span><strong>{stamp(data?.observed_at)}</strong></div>
        </div>

        {error ? <div className="ledger-alert" role="status">
          <strong>Ledger is temporarily unavailable</strong><span>{errorMessage}</span>
          <button type="button" className="button small" onClick={() => setRefreshKey((value) => value + 1)}>Retry</button>
        </div> : null}

        {!data && loading ? <div className="ledger-empty"><span className="ledger-spinner" /><strong>Connecting to the ledger</strong><p>Reading the durable execution record for this Run.</p></div> : null}
        {data && executions.length === 0 ? <div className="ledger-empty">
          <span className="ledger-empty-glyph" aria-hidden="true">⌁</span>
          <strong>{ACTIVE_RUNS.has(runState) ? "Waiting for remote submission" : "No remote execution recorded"}</strong>
          <p>{ACTIVE_RUNS.has(runState)
            ? "This Run is active. The panel will appear here once the remote worker records its first receipt."
            : "This Run has no remote-provider execution in its ledger."}</p>
        </div> : null}

        {selected ? <>
          {executions.length > 1 ? <nav className="ledger-attempts" aria-label="Remote executions">
            {executions.map((item, index) => <button key={item.execution_id} type="button"
              className={item.execution_id === selected.execution_id ? "is-selected" : ""}
              onClick={() => setSelectedId(item.execution_id)}>
              <span>Attempt {index + 1}</span><b className={`ledger-state ${tone(item.state)}`}>{item.state}</b>
            </button>)}
          </nav> : null}

          <section className="ledger-current">
            <div className="ledger-current-top">
              <div><span className="ledger-eyebrow">{selected.stage_id.toUpperCase()} · ATTEMPT</span>
                <h3>{selected.identity.design} <small>{selected.identity.top}</small></h3></div>
              <span className={`ledger-state ledger-state-lg ${tone(selected.state)}`}>{selected.state}</span>
            </div>
            <div className="ledger-stats">
              <div><span>REMOTE JOB</span><strong title={selected.remote_job_suffix ?? "Not assigned"}>{selected.remote_job_suffix ? `…${selected.remote_job_suffix}` : "Not assigned"}</strong></div>
              <div><span>EXPECTED TESTS</span><strong>{selected.identity.expected_tests ?? "Not declared"}</strong></div>
              <div><span>TIMEOUT</span><strong>{selected.identity.timeout_s}s</strong></div>
            </div>
            <div className="ledger-facts">
              <div><span>Provider version</span><code title={selected.provider_version_id}>{short(selected.provider_version_id, 32)}</code></div>
              <div><span>RTL entry</span><code title={selected.identity.entry_file}>{selected.identity.entry_file}</code></div>
              <div><span>Execution ID</span><code title={selected.execution_id}>{short(selected.execution_id, 36)}</code></div>
              <div><span>Attempt ID</span><code title={selected.attempt_id}>{short(selected.attempt_id, 36)}</code></div>
            </div>
          </section>

          <section className="ledger-section">
            <div className="ledger-section-title"><h3>Execution timeline</h3><span>{selected.receipts.length} recorded events</span></div>
            {selected.receipts.length ? <ol className="ledger-timeline">
              {selected.receipts.map((receipt) => <li key={receipt.seq} className={`ledger-event ${tone(receipt.outcome)}`}>
                <span className="ledger-event-mark" aria-hidden="true" />
                <div className="ledger-event-body">
                  <div className="ledger-event-title"><strong>{receipt.kind}</strong><span className={`ledger-state ${tone(receipt.outcome)}`}>{receipt.outcome}</span>
                    <time>{stamp(receipt.occurred_at)}</time></div>
                  {receipt.detail ? <p>{receipt.detail}</p> : null}
                  <div className="ledger-event-meta">
                    <span>Receipt #{receipt.seq}</span>
                    {receipt.tool ? <span>{receipt.tool.name} {receipt.tool.version} · {receipt.tool.parser}</span> : null}
                    {receipt.evidence_digest ? <code title={receipt.evidence_digest}>Evidence {short(receipt.evidence_digest, 25)}</code> : null}
                  </div>
                  <details className="ledger-digests"><summary>Request and response digests</summary>
                    <div><span>Request</span><code>{receipt.request_digest}</code></div>
                    <div><span>Response</span><code>{receipt.response_digest}</code></div>
                  </details>
                </div>
              </li>)}
            </ol> : <p className="ledger-muted">No action receipts have been written yet.</p>}
          </section>

          <section className="ledger-section ledger-integrity">
            <div className="ledger-section-title"><h3>Input and result identity</h3><span>SHA-256</span></div>
            <div><span>Input digest</span><code title={selected.input_digest}>{selected.input_digest}</code></div>
            <div><span>Attempt identity</span><code title={selected.attempt_identity}>{selected.attempt_identity}</code></div>
            <div><span>Result digest</span><code title={selected.result_digest ?? "Awaiting collected evidence"}>{selected.result_digest ?? "Awaiting collected evidence"}</code></div>
            <div><span>Idempotency key digest</span><code title={selected.idempotency_key_sha256}>{selected.idempotency_key_sha256}</code></div>
          </section>

          <section className="ledger-section ledger-lease">
            <div className="ledger-section-title"><h3>Worker lease</h3>
              <span className={`ledger-state ${tone(selected.lease?.state ?? "")}`}>{selected.lease?.state ?? "not recorded"}</span></div>
            {selected.lease ? <div className="ledger-lease-grid">
              <div><span>Heartbeat</span><strong>{stamp(selected.lease.heartbeat_at)}</strong></div>
              <div><span>Expires</span><strong>{stamp(selected.lease.expires_at)}</strong></div>
              <div><span>Fencing token</span><strong>#{selected.lease.fencing_token}</strong></div>
            </div> : <p className="ledger-muted">No worker lease is attached to this execution.</p>}
          </section>

          {delivery ? <section className={`ledger-delivery ${delivery.tone}`}>
            <span className="ledger-delivery-orbit" aria-hidden="true"><i /></span>
            <div><span className="ledger-eyebrow">RUN RESULT · RESULTS.XML GATE</span><h3>{delivery.title}</h3><p>{delivery.detail}</p></div>
            {manifestVersion !== null && runState === "PASSED" ? <span className="ledger-manifest">v{manifestVersion}</span> : null}
          </section> : null}
        </> : null}
      </div>
      <footer className="ledger-foot"><span>{shouldPoll ? "Auto refresh · every 3 seconds while active" : "Read-only execution history"}</span>
        <span>Provider success ≠ simulation PASS</span></footer>
    </aside>
  </div>, document.body);
}
