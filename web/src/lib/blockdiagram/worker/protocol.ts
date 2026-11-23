/**
 * Worker 协议：布局、校验、路由都是纯数据任务。
 *
 * 请求/响应都可结构化克隆（CanvasDoc 是纯 JSON），主线程只需要一个 TaskRunner。
 * 本地实现 `createLocalTaskRunner` 与 Worker 实现 `createWorkerTaskRunner` 行为一致，
 * 后者创建/调用失败时自动回退到本地，保证无 Worker 环境下功能不缺失。
 */
import { layeredLayout, type LayoutOptions, type LayoutPlan } from "../layout";
import { lintScope } from "../lint";
import type { CanvasDoc, CanvasIssue, Point } from "../types";
import { routeAll } from "../render/routing";

export type TaskKind = "layout" | "lint" | "route";

export interface LayoutPayload {
  doc: CanvasDoc;
  scopeId: string | null;
  options?: LayoutOptions;
}

export interface LintPayload {
  doc: CanvasDoc;
  scopeId: string | null;
}

export interface RoutePayload {
  endpoints: Record<string, { from: Point; to: Point }>;
  gap?: number;
}

export interface TaskPayloads {
  layout: LayoutPayload;
  lint: LintPayload;
  route: RoutePayload;
}

export interface TaskResults {
  layout: LayoutPlan;
  lint: CanvasIssue[];
  route: Record<string, Point[]>;
}

export type TaskRequest =
  | { id: number; kind: "layout"; payload: LayoutPayload }
  | { id: number; kind: "lint"; payload: LintPayload }
  | { id: number; kind: "route"; payload: RoutePayload };

export type TaskResponse =
  | { id: number; ok: true; result: LayoutPlan | CanvasIssue[] | Record<string, Point[]> }
  | { id: number; ok: false; error: string };

export interface TaskRunner {
  run(kind: "layout", payload: LayoutPayload): Promise<LayoutPlan>;
  run(kind: "lint", payload: LintPayload): Promise<CanvasIssue[]>;
  run(kind: "route", payload: RoutePayload): Promise<Record<string, Point[]>>;
  dispose(): void;
}

export function runTaskLocally(kind: "layout", payload: LayoutPayload): LayoutPlan;
export function runTaskLocally(kind: "lint", payload: LintPayload): CanvasIssue[];
export function runTaskLocally(kind: "route", payload: RoutePayload): Record<string, Point[]>;
export function runTaskLocally(
  kind: TaskKind,
  payload: TaskPayloads[TaskKind],
): TaskResults[TaskKind] {
  return computeAny(kind, payload);
}

function computeAny(
  kind: TaskKind,
  payload: TaskPayloads[TaskKind],
): TaskResults[TaskKind] {
  switch (kind) {
    case "layout": {
      const input = payload as LayoutPayload;
      return layeredLayout(input.doc, input.scopeId, input.options);
    }
    case "lint": {
      const input = payload as LintPayload;
      return lintScope(input.doc, input.scopeId);
    }
    case "route":
      return routeAll(payload as RoutePayload);
  }
}

export function computeTask(kind: "layout", payload: LayoutPayload): LayoutPlan;
export function computeTask(kind: "lint", payload: LintPayload): CanvasIssue[];
export function computeTask(kind: "route", payload: RoutePayload): Record<string, Point[]>;
export function computeTask(
  kind: TaskKind,
  payload: TaskPayloads[TaskKind],
): TaskResults[TaskKind] {
  return computeAny(kind, payload);
}

/** Worker 线程只调用这一个入口：统一包装异常，响应形状稳定。 */
export function dispatchTask(request: TaskRequest): TaskResponse {
  try {
    return { id: request.id, ok: true, result: computeAny(request.kind, request.payload) };
  } catch (error) {
    return {
      id: request.id,
      ok: false,
      error: error instanceof Error ? error.message : String(error),
    };
  }
}

export type { LayoutPlan, LayoutOptions };
