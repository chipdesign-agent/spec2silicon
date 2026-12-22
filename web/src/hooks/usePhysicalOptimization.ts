/** Session 快照是权威；事件只通知刷新，断流后带游标重连。 */
import { useCallback, useEffect, useRef, useState } from "react";
import type { WorkspaceClient } from "../api/workspace";
import type { OptimizationEvent, OptimizationView } from "../api/physicalOptimization";
import { ApiError } from "../api/shared";

export function usePhysicalOptimization(api: WorkspaceClient, design: string, sid: string) {
  const [view, setView] = useState<OptimizationView | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [events, setEvents] = useState<OptimizationEvent[]>([]);
  const [disconnected, setDisconnected] = useState(false);
  const [tick, setTick] = useState(0);
  const seq = useRef(0);
  const refresh = useCallback(() => setTick(x => x + 1), []);
  useEffect(() => { setView(null); setError(null); setEvents([]); seq.current = 0; }, [api, design, sid]);
  useEffect(() => {
    if (!sid) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function load() {
      try {
        const data = await api.optimizationSession(design, sid, controller.signal);
        if (controller.signal.aborted) return;
        setView(data); setError(null);
        timer = setTimeout(load, 5000);
      } catch (cause) {
        if (controller.signal.aborted) return;
        if (cause instanceof ApiError && [401, 403, 404].includes(cause.status)) setView(null);
        setError(cause);
      }
    }
    void load();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [api, design, sid, tick]);
  useEffect(() => {
    if (!sid || typeof EventSource === "undefined") return;
    let closed = false;
    let source: EventSource;
    let timer: ReturnType<typeof setTimeout>;
    const connect = () => {
      if (closed) return;
      source = new EventSource(`${api.optimizationEventsUrl(design, sid)}?after=${seq.current}`, { withCredentials: true });
      source.addEventListener("optimization", event => {
        try {
          const item: OptimizationEvent = JSON.parse((event as MessageEvent<string>).data);
          if (!Number.isInteger(item.seq) || item.seq <= seq.current) return;
          if (item.seq !== seq.current + 1) setDisconnected(true);
          seq.current = item.seq;
          setEvents(old => [...old.slice(-99), item]);
          refresh();
        } catch { setDisconnected(true); refresh(); }
      });
      source.onopen = () => setDisconnected(false);
      source.onerror = () => { source.close(); setDisconnected(true); refresh(); timer = setTimeout(connect, 5000); };
    };
    connect();
    return () => { closed = true; source?.close(); clearTimeout(timer); };
  }, [api, design, sid, refresh]);
  return { view, error, events, disconnected, refresh, setView };
}
