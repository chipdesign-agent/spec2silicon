/**
 * 运行事件流（C 批）：SSE 优先，断线补发靠 seq，连续失败退化为轮询。
 *
 * 约束：
 * - 事件按 seq 去重且单调，重连时从最后一个 seq 继续，不重放已展示的事件；
 * - 只有服务端事件能判定终态（job_finished / execution_stopped），不由前端推测；
 * - 退化为轮询时仍使用同一个 seq 游标，恢复后不会漏事件。
 */
import { useCallback, useEffect, useRef, useState } from "react";

import type { EnterpriseClient, RunEventV3, SpaceRefV3 } from "../api/enterprise";
import { SseParser } from "../api/sse";
import { errorMessage } from "../lib/errors";

const MAX_EVENTS = 500;
const BACKOFF_S = [1, 2, 4, 8];
const POLL_INTERVAL_MS = 2000;
const FAILURES_BEFORE_POLL = 3;
const FINISH_KINDS = new Set(["job_finished", "execution_stopped"]);

export interface RunEventsOptions {
  /** 外部已知终态时不再建流，只保留一次增量拉取。 */
  terminal?: boolean;
  enabled?: boolean;
}

export interface RunEventsState {
  events: RunEventV3[];
  latestSeq: number;
  connected: boolean;
  /** true 表示 SSE 已降级为轮询兜底。 */
  degraded: boolean;
  finished: boolean;
  error: string | null;
  refresh(): void;
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => window.setTimeout(resolve, ms));
}

export function useRunEvents(
  client: EnterpriseClient,
  space: SpaceRefV3,
  runId: string,
  options: RunEventsOptions = {},
): RunEventsState {
  const [events, setEvents] = useState<RunEventV3[]>([]);
  const [latestSeq, setLatestSeq] = useState(0);
  const [connected, setConnected] = useState(false);
  const [degraded, setDegraded] = useState(false);
  const [finished, setFinished] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [generation, setGeneration] = useState(0);

  const seqRef = useRef(0);
  const finishedRef = useRef(false);
  const { tenant, project, workspace } = space;
  const enabled = options.enabled ?? true;
  const terminal = options.terminal ?? false;

  const applyEvents = useCallback((incoming: RunEventV3[]) => {
    const fresh = incoming
      .filter((item) => item.seq > seqRef.current)
      .sort((left, right) => left.seq - right.seq);
    if (fresh.length === 0) {
      return;
    }
    const last = fresh[fresh.length - 1];
    if (last === undefined) {
      return;
    }
    seqRef.current = last.seq;
    setLatestSeq(seqRef.current);
    setEvents((previous) => [...previous, ...fresh].slice(-MAX_EVENTS));
    if (fresh.some((item) => FINISH_KINDS.has(item.kind))) {
      finishedRef.current = true;
      setFinished(true);
    }
  }, []);

  const refresh = useCallback(() => {
    setError(null);
    setGeneration((value) => value + 1);
  }, []);

  // 同一组件切换执行或工作区时，游标与终态只属于原事件流，不能带入新流。
  useEffect(() => {
    seqRef.current = 0;
    finishedRef.current = false;
    setEvents([]);
    setLatestSeq(0);
    setConnected(false);
    setDegraded(false);
    setFinished(false);
    setError(null);
  }, [client, tenant, project, workspace, runId]);

  useEffect(() => {
    if (!enabled || !runId) {
      return undefined;
    }
    let disposed = false;
    const controller = new AbortController();
    const target: SpaceRefV3 = { tenant, project, workspace };

    async function pullOnce(): Promise<void> {
      const page = await client.runEventsPage(target, runId, seqRef.current, undefined, controller.signal);
      if (!disposed) applyEvents(page.items);
    }

    async function poll(): Promise<void> {
      setDegraded(true);
      while (!disposed && !finishedRef.current) {
        try {
          await pullOnce();
        } catch (cause) {
          if (!disposed) {
            setError(errorMessage(cause));
          }
        }
        if (disposed || finishedRef.current) {
          return;
        }
        await sleep(POLL_INTERVAL_MS);
      }
    }

    async function connect(): Promise<void> {
      let failures = 0;
      while (!disposed && !finishedRef.current) {
        try {
          const response = await client.streamRunEvents(
            target,
            runId,
            seqRef.current,
            controller.signal,
          );
          const reader = response.body?.getReader();
          if (!reader) {
            throw new Error("SSE 响应缺少可读流");
          }
          setConnected(true);
          setDegraded(false);
          setError(null);
          failures = 0;
          const decoder = new TextDecoder();
          const parser = new SseParser();
          while (!disposed && !finishedRef.current) {
            const { value, done } = await reader.read();
            if (done) {
              break;
            }
            const frames = parser.push(decoder.decode(value, { stream: true }));
            const parsed: RunEventV3[] = [];
            for (const frame of frames) {
              try {
                parsed.push(JSON.parse(frame.data) as RunEventV3);
              } catch {
                // 单帧损坏不终止整条流；下一帧仍按 seq 去重。
              }
            }
            if (!disposed) applyEvents(parsed);
          }
          setConnected(false);
          if (disposed || finishedRef.current) {
            return;
          }
          // 服务端正常关闭（终态 / 会话失效）：用增量接口确认一次再决定是否重连。
          await pullOnce();
          if (finishedRef.current) {
            return;
          }
          continue;
        } catch (cause) {
          if (disposed || controller.signal.aborted) {
            return;
          }
          setConnected(false);
          failures += 1;
          setError(errorMessage(cause));
          if (failures >= FAILURES_BEFORE_POLL) {
            await poll();
            return;
          }
          const backoff = BACKOFF_S[Math.min(failures - 1, BACKOFF_S.length - 1)] ?? 1;
          await sleep(backoff * 1000);
        }
      }
    }

    if (terminal) {
      void pullOnce()
        .catch((cause: unknown) => {
          if (!disposed) {
            setError(errorMessage(cause));
          }
        })
        .finally(() => {
          if (!disposed) {
            setFinished(true);
          }
        });
    } else {
      void connect();
    }

    return () => {
      disposed = true;
      controller.abort();
    };
  }, [
    client,
    tenant,
    project,
    workspace,
    runId,
    enabled,
    terminal,
    generation,
    applyEvents,
  ]);

  return { events, latestSeq, connected, degraded, finished, error, refresh };
}
