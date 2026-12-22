import { useEffect, useState } from "react";
import type { EnterpriseClient, ExecutionLogV3, SpaceRefV3 } from "../../api/enterprise";
import { CapabilityNotice } from "../CapabilityNotice";

export function ExecutionLogPanel({ client, scope, executionId, active, compact = false }: {
  client: EnterpriseClient; scope: SpaceRefV3; executionId: string; active: boolean; compact?: boolean;
}) {
  const [log, setLog] = useState<ExecutionLogV3 | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [follow, setFollow] = useState(active);
  const [tick, setTick] = useState(0);
  const [query, setQuery] = useState("");
  const [expanded, setExpanded] = useState(false);
  const { tenant, project, workspace } = scope;
  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    async function read() {
      try {
        const next = await client.executionLogs({ tenant, project, workspace }, executionId, controller.signal);
        if (controller.signal.aborted) return;
        setLog(next); setError(null);
        if (follow && active) timer = setTimeout(() => void read(), 2500);
      } catch (cause) {
        if (!controller.signal.aborted) { setLog(null); setError(cause); }
      }
    }
    void read();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [client, tenant, project, workspace, executionId, follow, active, tick]);
  const lines = log?.text.trimEnd().split("\n") ?? [];
  const excerpt = lines.filter(line => !line.includes("chipdesign.runtime.process: exec start") &&
    !/chipdesign\.runtime\.process: exec end command_key=[\w.]+\.version\b/.test(line)).slice(-8);
  const hasMore = excerpt.length < lines.length;
  const visibleLines = expanded ? lines : excerpt;
  if (compact) return <section className="rc-inline-log" aria-label="Execution log preview">
    <div className="rc-log-toolbar">
      <strong>Execution log</strong>
      {log?.truncated ? <small className="muted">Truncated preview</small> : null}
      <div className="rc-job-actions">
        {hasMore ? <button type="button" className="button small" aria-expanded={expanded}
          onClick={() => { setExpanded(!expanded); setQuery(""); }}>{expanded ? "Show excerpt" : "Show captured preview"}</button> : null}
        <button type="button" className="button small" onClick={() => setTick((v) => v + 1)}>Refresh</button>
      </div>
    </div>
    <CapabilityNotice error={error} capability="Execution logs" />
    {!log && !error ? <small className="rc-log-status" role="status">Loading log preview…</small> : null}
    {expanded ? <label className="rc-log-filter">Filter log lines <input value={query} onChange={(e) => setQuery(e.target.value)} /></label> : null}
    {log ? <pre aria-label="Execution log" className="rc-log-output">{visibleLines.filter((line) =>
      line.toLowerCase().includes(query.toLowerCase())).join("\n") || "No matching log lines."}</pre> : null}
  </section>;
  return <section className="stack execution-log-panel" aria-label="Execution log preview">
    <h4>Execution {executionId}</h4>
    <div className="row wrap"><label>Filter log lines <input value={query} onChange={(e) => setQuery(e.target.value)} /></label>
      {active ? <label><input type="checkbox" checked={follow} onChange={(e) => setFollow(e.target.checked)} /> Refresh preview while running</label> : null}
      <button type="button" onClick={() => setTick((v) => v + 1)}>Refresh logs</button></div>
    <CapabilityNotice error={error} capability="Execution logs" />
    {!log && !error ? <p role="status">Loading log preview…</p> : null}
    {log ? <><p className="muted">{log.bytes} source bytes · {log.truncated ? "Truncated prefix; this is not the complete log or a live tail." : "Current log preview; no incremental tail API is available."}</p>
      <pre aria-label="Execution log" className="run-event-console">{log.text.split("\n").filter((line) => line.toLowerCase().includes(query.toLowerCase())).join("\n") || "No matching log lines."}</pre></> : null}
  </section>;
}
