/**
 * TaskRunner 的两个实现：
 * - 本地：直接调用纯函数，没有 Worker 也能跑（replay/CI/测试）；
 * - Worker：postMessage 调用；创建失败、报错或超时都回退到本地，
 *   并把该 Worker 标记为停用，避免持续失败。
 */
import {
  runTaskLocally,
  type LayoutPayload,
  type LayoutPlan,
  type TaskKind,
  type TaskPayloads,
  type TaskRequest,
  type TaskResponse,
  type TaskRunner,
} from "./protocol";
import type { CanvasIssue, Point } from "../types";

export interface WorkerPort {
  postMessage(message: unknown): void;
  terminate?(): void;
  onmessage: ((event: { data: unknown }) => void) | null;
  onerror?: ((event: unknown) => void) | null;
}

export type WorkerFactory = () => WorkerPort | null;

export const TASK_TIMEOUT_MS = 8000;

interface PendingTask {
  kind: TaskKind;
  payload: TaskPayloads[TaskKind];
  resolve(value: unknown): void;
  reject(error: unknown): void;
  timer: ReturnType<typeof setTimeout> | null;
}

function compute(kind: TaskKind, payload: TaskPayloads[TaskKind]): unknown {
  if (kind === "layout") {
    return runTaskLocally("layout", payload as LayoutPayload);
  }
  if (kind === "lint") {
    return runTaskLocally("lint", payload as TaskPayloads["lint"]);
  }
  return runTaskLocally("route", payload as TaskPayloads["route"]);
}

function runLocal(kind: TaskKind, payload: TaskPayloads[TaskKind]): Promise<unknown> {
  try {
    return Promise.resolve(compute(kind, payload));
  } catch (error) {
    return Promise.reject(error);
  }
}

export function createLocalTaskRunner(): TaskRunner {
  const run = (kind: TaskKind, payload: TaskPayloads[TaskKind]): Promise<unknown> =>
    runLocal(kind, payload);
  return {
    run: run as TaskRunner["run"],
    dispose: () => undefined,
  };
}

export interface WorkerRunnerOptions {
  timeoutMs?: number;
}

export function createWorkerTaskRunner(
  factory: WorkerFactory,
  options: WorkerRunnerOptions = {},
): TaskRunner {
  const timeoutMs = options.timeoutMs ?? TASK_TIMEOUT_MS;
  const pending = new Map<number, PendingTask>();
  let worker: WorkerPort | null = null;
  let disabled = false;
  let nextId = 1;

  const settle = (entry: PendingTask, action: () => void): void => {
    if (entry.timer !== null) {
      clearTimeout(entry.timer);
      entry.timer = null;
    }
    action();
  };

  const fallbackAll = (): void => {
    const entries = [...pending.values()];
    pending.clear();
    for (const entry of entries) {
      settle(entry, () => resolveLocal(entry));
    }
  };

  const resolveLocal = (entry: PendingTask): void => {
    try {
      entry.resolve(compute(entry.kind, entry.payload));
    } catch (error) {
      entry.reject(error);
    }
  };

  const disable = (): void => {
    disabled = true;
    if (worker !== null) {
      worker.onmessage = null;
      worker.onerror = null;
      worker.terminate?.();
      worker = null;
    }
  };

  const ensureWorker = (): WorkerPort | null => {
    if (disabled) {
      return null;
    }
    if (worker !== null) {
      return worker;
    }
    try {
      worker = factory();
    } catch {
      worker = null;
    }
    if (worker === null) {
      disabled = true;
      return null;
    }
    worker.onmessage = (event) => {
      const response = event.data as TaskResponse | null;
      if (response === null || typeof response !== "object" || typeof response.id !== "number") {
        return;
      }
      const entry = pending.get(response.id);
      if (entry === undefined) {
        return;
      }
      pending.delete(response.id);
      if (response.ok) {
        settle(entry, () => entry.resolve(response.result));
      } else {
        settle(entry, () => resolveLocal(entry));
      }
    };
    worker.onerror = () => {
      disable();
      fallbackAll();
    };
    return worker;
  };

  const run = (kind: TaskKind, payload: TaskPayloads[TaskKind]): Promise<unknown> => {
    const port = ensureWorker();
    if (port === null) {
      return runLocal(kind, payload);
    }
    const id = nextId;
    nextId += 1;
    return new Promise((resolve, reject) => {
      const entry: PendingTask = {
        kind,
        payload,
        resolve,
        reject,
        timer: null,
      };
      pending.set(id, entry);
      entry.timer = setTimeout(() => {
        pending.delete(id);
        settle(entry, () => resolveLocal(entry));
        disable();
        fallbackAll();
      }, timeoutMs);
      const request: TaskRequest = { id, kind, payload } as TaskRequest;
      try {
        port.postMessage(request);
      } catch {
        pending.delete(id);
        disable();
        settle(entry, () => resolveLocal(entry));
        fallbackAll();
      }
    });
  };

  return {
    run: run as TaskRunner["run"],
    dispose: () => {
      const entries = [...pending.values()];
      pending.clear();
      for (const entry of entries) {
        settle(entry, () => entry.reject(new Error("runner disposed")));
      }
      disable();
    },
  };
}

export type { TaskRunner, LayoutPlan, CanvasIssue, Point };
