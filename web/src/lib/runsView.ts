/**
 * 运行列表的视图状态：筛选、排序、密度与保存视图。
 *
 * 全部为纯函数或显式传入 Storage 的读写，不直接触碰 window：
 * 测试可以传入假 Storage，SSR/隐私模式下也不会因 localStorage 抛错而中断渲染。
 * 服务端只支持 ``limit``，因此这里只做客户端筛选与排序，不冒充服务端查询能力。
 */
import type { RunStatus, RunSummary } from "../api/types";
import { elapsedSeconds } from "./format";

export type RunSort = "newest" | "oldest" | "longest" | "status";

export type RunsDensity = "comfortable" | "compact";

export interface RunsView {
  status: RunStatus | "ALL";
  sort: RunSort;
  density: RunsDensity;
  query: string;
}

export const DEFAULT_RUNS_VIEW: RunsView = {
  status: "ALL",
  sort: "newest",
  density: "comfortable",
  query: "",
};

/** 与状态筛选下拉保持同一顺序：先看在跑的，再看已收口的。 */
export const RUN_STATUS_FILTERS: readonly (RunStatus | "ALL")[] = [
  "ALL",
  "RUNNING",
  "PENDING",
  "PASSED",
  "FAILED",
  "BLOCKED",
  "INTERRUPTED",
  "ERROR",
];

const SORTS: readonly RunSort[] = ["newest", "oldest", "longest", "status"];
const DENSITIES: readonly RunsDensity[] = ["comfortable", "compact"];

function isStatus(value: string): value is RunStatus {
  return RUN_STATUS_FILTERS.includes(value as RunStatus);
}

/** 只接受已知取值，非法参数回落默认值，不把脏 URL 带进界面。 */
export function parseRunsView(params: URLSearchParams): RunsView {
  const status = params.get("status") ?? "";
  const sort = params.get("sort") ?? "";
  const density = params.get("density") ?? "";
  return {
    status: isStatus(status) ? status : DEFAULT_RUNS_VIEW.status,
    sort: SORTS.includes(sort as RunSort) ? (sort as RunSort) : DEFAULT_RUNS_VIEW.sort,
    density: DENSITIES.includes(density as RunsDensity)
      ? (density as RunsDensity)
      : DEFAULT_RUNS_VIEW.density,
    query: (params.get("q") ?? "").slice(0, 120),
  };
}

/** 默认值不写进 URL，保持分享链接短且稳定。 */
export function toRunsViewParams(view: RunsView): URLSearchParams {
  const params = new URLSearchParams();
  if (view.status !== DEFAULT_RUNS_VIEW.status) {
    params.set("status", view.status);
  }
  if (view.sort !== DEFAULT_RUNS_VIEW.sort) {
    params.set("sort", view.sort);
  }
  if (view.density !== DEFAULT_RUNS_VIEW.density) {
    params.set("density", view.density);
  }
  const query = view.query.trim();
  if (query) {
    params.set("q", query);
  }
  return params;
}

export function sameRunsView(left: RunsView, right: RunsView): boolean {
  return (
    left.status === right.status &&
    left.sort === right.sort &&
    left.density === right.density &&
    left.query.trim() === right.query.trim()
  );
}

function submittedMillis(run: RunSummary): number {
  const parsed = Date.parse(run.submitted_at);
  return Number.isNaN(parsed) ? 0 : parsed;
}

function durationOf(run: RunSummary, now: number): number | null {
  return elapsedSeconds(run.started_at ?? run.submitted_at, run.finished_at, now);
}

function statusRank(run: RunSummary): number {
  const index = RUN_STATUS_FILTERS.indexOf(run.status);
  return index === -1 ? RUN_STATUS_FILTERS.length : index;
}

/**
 * 先过滤再排序。耗时未知的运行固定排在已知耗时之后，
 * 不把 ``—`` 当成 0 秒参与比较。
 */
export function selectRuns(
  runs: readonly RunSummary[],
  view: RunsView,
  now: number = Date.now(),
): RunSummary[] {
  const needle = view.query.trim().toLowerCase();
  const filtered = runs.filter((run) => {
    if (view.status !== "ALL" && run.status !== view.status) {
      return false;
    }
    if (!needle) {
      return true;
    }
    return (
      run.run_id.toLowerCase().includes(needle) || run.design.toLowerCase().includes(needle)
    );
  });

  const sorted = [...filtered];
  switch (view.sort) {
    case "oldest":
      sorted.sort((left, right) => submittedMillis(left) - submittedMillis(right));
      break;
    case "longest":
      sorted.sort((left, right) => {
        const leftDuration = durationOf(left, now);
        const rightDuration = durationOf(right, now);
        if (leftDuration === null && rightDuration === null) {
          return submittedMillis(right) - submittedMillis(left);
        }
        if (leftDuration === null) {
          return 1;
        }
        if (rightDuration === null) {
          return -1;
        }
        return rightDuration - leftDuration;
      });
      break;
    case "status":
      sorted.sort(
        (left, right) =>
          statusRank(left) - statusRank(right) || submittedMillis(right) - submittedMillis(left),
      );
      break;
    case "newest":
    default:
      sorted.sort((left, right) => submittedMillis(right) - submittedMillis(left));
      break;
  }
  return sorted;
}

// ------------------------------------------------------------------ 保存视图

export interface SavedRunsView {
  id: string;
  name: string;
  view: RunsView;
  saved_at: string;
}

/** 版本化 key：以后改结构时不会读到旧对象。 */
export const SAVED_VIEWS_KEY = "cda.runs.savedViews.v1";

const MAX_SAVED_VIEWS = 12;
const MAX_NAME_CHARS = 40;

export type StorageReader = Pick<Storage, "getItem">;
export type StorageWriter = Pick<Storage, "setItem" | "removeItem">;

function isSavedView(value: unknown): value is SavedRunsView {
  if (typeof value !== "object" || value === null) {
    return false;
  }
  const record = value as Record<string, unknown>;
  const view = record["view"];
  return (
    typeof record["id"] === "string" &&
    typeof record["name"] === "string" &&
    typeof record["saved_at"] === "string" &&
    typeof view === "object" &&
    view !== null
  );
}

/** 存储不可用或内容损坏时返回空列表：保存视图是便利功能，不能挡住主流程。 */
export function readSavedViews(storage: StorageReader | null): SavedRunsView[] {
  if (!storage) {
    return [];
  }
  try {
    const raw = storage.getItem(SAVED_VIEWS_KEY);
    if (!raw) {
      return [];
    }
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) {
      return [];
    }
    return parsed.filter(isSavedView).map((item) => ({
      ...item,
      view: { ...DEFAULT_RUNS_VIEW, ...item.view },
    }));
  } catch {
    return [];
  }
}

function persist(storage: StorageWriter | null, views: readonly SavedRunsView[]): void {
  if (!storage) {
    return;
  }
  try {
    storage.setItem(SAVED_VIEWS_KEY, JSON.stringify(views));
  } catch {
    // 配额或隐私模式失败时保持内存中的列表，不弹假成功提示。
  }
}

/** 同名视图覆盖旧定义；超过上限时淘汰最早保存的一条。 */
export function addSavedView(
  storage: StorageWriter | null,
  existing: readonly SavedRunsView[],
  name: string,
  view: RunsView,
  now: Date = new Date(),
): SavedRunsView[] {
  const trimmed = name.trim().slice(0, MAX_NAME_CHARS);
  if (!trimmed) {
    return [...existing];
  }
  const next: SavedRunsView = {
    id: `${now.getTime().toString(36)}-${Math.random().toString(36).slice(2, 8)}`,
    name: trimmed,
    view: { ...view, query: view.query.trim() },
    saved_at: now.toISOString(),
  };
  const kept = existing.filter((item) => item.name !== trimmed);
  const merged = [next, ...kept].slice(0, MAX_SAVED_VIEWS);
  persist(storage, merged);
  return merged;
}

export function removeSavedView(
  storage: StorageWriter | null,
  existing: readonly SavedRunsView[],
  id: string,
): SavedRunsView[] {
  const merged = existing.filter((item) => item.id !== id);
  persist(storage, merged);
  return merged;
}
