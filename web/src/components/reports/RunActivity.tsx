import { useEffect, useMemo, useRef, useState } from "react";
import type { EnterpriseClient, SpaceRefV3 } from "../../api/enterprise";
import type { WorkspaceClient } from "../../api/workspace";
import { useRunEvents, EVENT_WINDOW } from "../../hooks/useRunEvents";
import { CapabilityNotice } from "../CapabilityNotice";
import { NotificationFeed } from "../activity/NotificationFeed";

export function RunActivity({ api, client, scope, id, root, active, expanded, onRefresh }: {
  expanded: boolean;
  api: WorkspaceClient; client: EnterpriseClient; scope: SpaceRefV3; id: string; root: string; active: boolean; onRefresh: () => void;
}) {
  const feed = useRunEvents(client, scope, id, active, onRefresh);
  const [query, setQuery] = useState("");
  const [kind, setKind] = useState("");
  const [tail, setTail] = useState(true);
  const viewport = useRef<HTMLDivElement>(null);
  const kinds = useMemo(() => [...new Set(feed.events.map((event) => event.kind))].sort(), [feed.events]);
  const visible = feed.events.filter((event) => (!kind || event.kind === kind)
    && `${event.kind} ${event.job_id ?? ""} ${JSON.stringify(event.payload)}`.toLowerCase().includes(query.toLowerCase()));
  useEffect(() => {
    if (expanded && tail && viewport.current) viewport.current.scrollTop = viewport.current.scrollHeight;
  }, [expanded, tail, feed.events.length, feed.events.at(-1)?.seq]);
  return <section className="panel stack" aria-label="Run activity">
    <header className="row wrap"><h2>Activity &amp; live console</h2><span role="status">{feed.status}</span>
      <button type="button" onClick={() => feed.setPaused(!feed.paused)}>{feed.paused ? "Resume events" : "Pause events"}</button>
      <button type="button" onClick={feed.retry} disabled={feed.paused}>Reconnect</button></header>
    <CapabilityNotice error={feed.error} capability="Run events" />
    {feed.gap ? <p role="status">Event sequence gap detected. The authoritative run snapshot was requested; the event history may be incomplete.</p> : null}
    <p className="muted">Run-scoped activity, not simulation evidence. Keeping the latest {EVENT_WINDOW} events in memory. Execution log previews are available under each job.</p>
    <div className="row wrap"><label>Search events <input value={query} onChange={(e) => setQuery(e.target.value)} /></label>
      <label>Event kind <select value={kind} onChange={(e) => setKind(e.target.value)}><option value="">All kinds</option>
        {kinds.map((value) => <option key={value}>{value}</option>)}</select></label>
      <label><input type="checkbox" checked={tail} onChange={(e) => setTail(e.target.checked)} /> Follow latest</label></div>
    <div ref={viewport} className="run-event-console" tabIndex={0} aria-label="Run event console">
      {visible.map((event) => <details key={event.seq}><summary><code>#{event.seq}</code> · {new Date(event.created_at).toLocaleTimeString()} · {event.kind}{event.job_id ? ` · Job ${event.job_id}` : ""}</summary>
        <pre>{JSON.stringify(event.payload, null, 2)}</pre></details>)}
      {!visible.length && !feed.error ? <p>{feed.status === "Connecting" ? "Loading activity…" : "No events match the current view."}</p> : null}
    </div>
    <p className="muted">The console above is the live, in-memory window. Debug, patch decisions and child-run links are also persisted as events and listed below; they survive a reload.</p>
    <NotificationFeed api={api} runId={id} root={root} heading="Persistent notifications for this run" />
  </section>;
}
