import { useEffect, useRef, useState } from "react";
import type { EnterpriseClient, RunEventV3, SpaceRefV3 } from "../api/enterprise";
import { ApiError } from "../api/shared";
import { readEventStream, validateEvent } from "../lib/runEvents";

export const EVENT_WINDOW = 500;
export function useRunEvents(client: EnterpriseClient, scope: SpaceRefV3, id: string, active: boolean, refresh: () => void) {
  const [events, setEvents] = useState<RunEventV3[]>([]);
  const [status, setStatus] = useState("Connecting");
  const [error, setError] = useState<unknown>(null);
  const [gap, setGap] = useState(false);
  const [paused, setPaused] = useState(false);
  const [retry, setRetry] = useState(0);
  const refreshRef = useRef(refresh);
  refreshRef.current = refresh;
  const { tenant, project, workspace } = scope;
  useEffect(() => {
    const controller = new AbortController();
    const signal = controller.signal;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let refreshTimer: ReturnType<typeof setTimeout> | undefined;
    let snapshotTimer: ReturnType<typeof setInterval> | undefined;
    let cursor = 0;
    const currentScope = { tenant, project, workspace };
    setEvents([]); setGap(false); setError(null);
    if (paused) { setStatus("Paused"); return () => controller.abort(); }
    setStatus("Connecting");
    function reconcile() {
      if (signal.aborted || refreshTimer !== undefined) return;
      refreshTimer = setTimeout(() => { refreshTimer = undefined; if (!signal.aborted) refreshRef.current(); }, 400);
    }
    function accept(event: RunEventV3, allowGap = false) {
      if (signal.aborted || event.seq <= cursor) return;
      if (event.seq !== cursor + 1) {
        setGap(true); reconcile();
        if (!allowGap) throw new Error("Event sequence gap; recovering from the event page and run snapshot.");
      }
      cursor = event.seq;
      setEvents((old) => [...old, event].slice(-EVENT_WINDOW));
      reconcile();
    }
    async function page() {
      // 分页追赶但不无限占据主线程；超过一批后下一轮继续。
      for (let n = 0; n < 20 && !signal.aborted; n++) {
        const result = await client.runEventsPage(currentScope, id, cursor, 200, signal);
        if (signal.aborted) return false;
        if (result.run_id !== id || !Array.isArray(result.items) || result.items.length > 200
          || !Number.isSafeInteger(result.latest_seq) || result.latest_seq < cursor) throw new Error("Invalid event page.");
        const before = cursor;
        for (const event of result.items.map((v) => validateEvent(v, id)).sort((a, b) => a.seq - b.seq)) {
          if (event.seq > result.latest_seq) throw new Error("Invalid event cursor.");
          accept(event, true);
        }
        if (cursor >= result.latest_seq) return true;
        if (cursor === before) throw new Error("Event history has a gap; retry to reload the authoritative run.");
      }
      return false;
    }
    function schedule() { if (!signal.aborted) timer = setTimeout(() => void connect(), 3000); }
    async function connect() {
      try {
        const caughtUp = await page();
        if (signal.aborted) return;
        setError(null);
        if (!caughtUp) { setStatus("Catching up"); schedule(); return; }
        if (!active) { setStatus("Complete"); return; }
        setStatus("Connecting");
        const response = await client.streamRunEvents(currentScope, id, cursor, signal);
        if (signal.aborted) { await response.body?.cancel(); return; }
        setStatus("Live");
        await readEventStream(response, id, signal, accept);
        if (signal.aborted) return;
        reconcile();
        setStatus("Reconnecting · event polling");
      } catch (cause) {
        if (signal.aborted) return;
        setError(cause);
        if (cause instanceof ApiError && [401, 403, 404].includes(cause.status)) {
          clearInterval(snapshotTimer); clearTimeout(refreshTimer);
          setEvents([]); setStatus("Unavailable"); refreshRef.current(); return;
        }
        setStatus("Reconnecting · event polling");
      }
      schedule();
    }
    // 每个 Run 仅在统一订阅层做快照对账，包含 FAILED 父 Run 上仍可发生的审批事件。
    if (active) snapshotTimer = setInterval(() => {
      if (!signal.aborted && !document.hidden) reconcile();
    }, 10000);
    void connect();
    return () => { controller.abort(); clearTimeout(timer); clearTimeout(refreshTimer); clearInterval(snapshotTimer); };
  }, [client, tenant, project, workspace, id, active, paused, retry]);
  return { events, status, error, gap, paused, setPaused, retry: () => setRetry((v) => v + 1) };
}
