/** 运行详情轮询：命中终态即停；无变化时退避到 5s，页面隐藏时降到低频。 */
import { useCallback, useEffect, useRef, useState } from "react";

import type { ApiClient } from "../api/client";
import type { RunDetail } from "../api/types";
import { isTerminal } from "../lib/honesty";

const INITIAL_DELAY_MS = 2000;
const MAX_DELAY_MS = 5000;

export interface RunState {
  data: RunDetail | null;
  error: unknown;
  loading: boolean;
  refresh: () => void;
}

export function useRun(client: ApiClient, runId: string | undefined): RunState {
  const [data, setData] = useState<RunDetail | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [loading, setLoading] = useState(true);
  const [tick, setTick] = useState(0);
  const delayRef = useRef(INITIAL_DELAY_MS);
  const signatureRef = useRef("");

  const refresh = useCallback(() => {
    setTick((value) => value + 1);
  }, []);

  useEffect(() => {
    if (!runId) {
      setLoading(false);
      return;
    }

    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let controller: AbortController | null = null;
    // 首轮请求不等可见性：后台标签页打开深链时也要能加载出运行详情，
    // 只有后续轮询才在页面隐藏时退避。
    let attempted = false;

    const signatureOf = (detail: RunDetail) =>
      `${detail.status}|${detail.history.length}|${detail.artifact_count}`;

    const schedule = (ms: number) => {
      timer = setTimeout(() => {
        void loop();
      }, ms);
    };

    const loop = async () => {
      if (attempted && document.hidden) {
        schedule(MAX_DELAY_MS);
        return;
      }
      attempted = true;
      controller = new AbortController();
      try {
        const detail = await client.getRun(runId, controller.signal);
        if (cancelled) {
          return;
        }
        setData(detail);
        setError(null);
        setLoading(false);
        if (isTerminal(detail.status)) {
          return;
        }
        const signature = signatureOf(detail);
        delayRef.current =
          signature === signatureRef.current
            ? Math.min(delayRef.current * 1.5, MAX_DELAY_MS)
            : INITIAL_DELAY_MS;
        signatureRef.current = signature;
        schedule(delayRef.current);
      } catch (cause: unknown) {
        if (cancelled || (cause instanceof DOMException && cause.name === "AbortError")) {
          return;
        }
        setError(cause);
        setLoading(false);
        schedule(MAX_DELAY_MS);
      }
    };

    setLoading(true);
    void loop();

    return () => {
      cancelled = true;
      controller?.abort();
      if (timer) {
        clearTimeout(timer);
      }
    };
  }, [client, runId, tick]);

  return { data, error, loading, refresh };
}
