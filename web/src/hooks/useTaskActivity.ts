import { useEffect, useMemo, useState } from "react";
import type { EnterpriseClient, SpaceRefV3 } from "../api/enterprise";

interface ActivityState {
  scopeKey: string;
  tokens: string[];
}

function readSeen(key: string): Set<string> {
  try {
    const value: unknown = JSON.parse(localStorage.getItem(key) ?? "[]");
    return new Set(Array.isArray(value) ? value.filter((x): x is string => typeof x === "string") : []);
  } catch { return new Set(); }
}

/** Notification dots track identifiers, without exposing counts or marking failed loads read. */
export function useTaskActivity(client: EnterpriseClient, scope: SpaceRefV3 | null, open: boolean) {
  const tenant = scope?.tenant, project = scope?.project, workspace = scope?.workspace;
  const key = tenant && project && workspace ? `cda.taskSeen.${JSON.stringify([tenant, project, workspace])}` : "";
  const api = useMemo(() => tenant && project && workspace
    ? client.workspace({ tenant, project, workspace }) : null, [client, tenant, project, workspace]);
  const [activity, setActivity] = useState<ActivityState>({ scopeKey: "", tokens: [] });
  const [seen, setSeen] = useState<{ key: string; tokens: Set<string> }>({ key: "", tokens: new Set() });

  useEffect(() => {
    setSeen({ key, tokens: key ? readSeen(key) : new Set() });
    const sync = (event: StorageEvent) => {
      if (event.key === key) setSeen({ key, tokens: readSeen(key) });
    };
    window.addEventListener("storage", sync);
    return () => window.removeEventListener("storage", sync);
  }, [key]);

  useEffect(() => {
    if (!api || !key) return;
    let controller: AbortController | null = null;
    let disposed = false;
    const poll = async () => {
      controller?.abort();
      controller = new AbortController();
      const signal = controller.signal;
      const [events, runs, physical] = await Promise.allSettled([
        Promise.resolve().then(() => api.notifications({ limit: 100 }, signal)),
        Promise.resolve().then(() => api.runs({ limit: 100 }, signal)),
        Promise.resolve().then(() => api.orfsRuns(100, signal)),
      ]);
      if (disposed || signal.aborted) return;
      const tokens: string[] = [];
      if (events.status === "fulfilled") {
        for (const event of events.value.items) tokens.push(`event:${event.run_id}:${event.event_id}`);
      }
      if (runs.status === "fulfilled") {
        for (const run of runs.value.items) {
          if (run.state === "QUEUED") tokens.push(`run:${run.run_id}:queued`);
          if (run.finished_at) tokens.push(`run:${run.run_id}:${run.finished_at}`);
        }
      }
      if (physical.status === "fulfilled") {
        for (const run of physical.value) {
          if (run.status === "pending") tokens.push(`orfs:${run.runId}:pending`);
          if (run.finishedAt) tokens.push(`orfs:${run.runId}:${run.finishedAt}`);
        }
      }
      if ([events, runs, physical].some((result) => result.status === "fulfilled")) {
        setActivity((previous) => ({ scopeKey: key, tokens: [...new Set([
          ...tokens, ...(previous.scopeKey === key ? previous.tokens : []),
        ])].slice(0, 500) }));
      }
    };
    void poll();
    const timer = window.setInterval(() => void poll(), 30_000);
    return () => { disposed = true; controller?.abort(); window.clearInterval(timer); };
  }, [api, key]);

  useEffect(() => {
    if (!open || !key || activity.scopeKey !== key || seen.key !== key) return;
    const merged = new Set([...activity.tokens, ...seen.tokens]);
    if (activity.tokens.every((token) => seen.tokens.has(token))) return;
    const bounded = [...merged].slice(0, 500);
    try { localStorage.setItem(key, JSON.stringify(bounded)); } catch { /* session-only read state */ }
    setSeen({ key, tokens: new Set(bounded) });
  }, [open, key, activity, seen]);

  return Boolean(key && activity.scopeKey === key && seen.key === key
    && activity.tokens.some((token) => !seen.tokens.has(token)));
}
