/** 运行列表视图逻辑：URL 解析、过滤排序与保存视图的边界。 */
import { describe, expect, it } from "vitest";

import type { RunSummary } from "../api/types";
import {
  DEFAULT_RUNS_VIEW,
  addSavedView,
  parseRunsView,
  readSavedViews,
  removeSavedView,
  sameRunsView,
  selectRuns,
  toRunsViewParams,
  type SavedRunsView,
} from "./runsView";

function run(overrides: Partial<RunSummary>): RunSummary {
  return {
    run_id: "v2-20261121T000000Z-aaaa",
    design: "fifo",
    status: "PASSED",
    submitted_at: "2026-11-21T00:00:00Z",
    started_at: "2026-11-21T00:00:05Z",
    finished_at: "2026-11-21T00:00:25Z",
    isolation: {},
    artifact_count: 3,
    counts: null,
    ...overrides,
  };
}

/** 只实现 getItem/setItem/removeItem 的假存储，用来验证读写与容错。 */
function memoryStorage(initial?: string) {
  const data = new Map<string, string>();
  if (initial !== undefined) {
    data.set("cda.runs.savedViews.v1", initial);
  }
  return {
    getItem: (key: string) => data.get(key) ?? null,
    setItem: (key: string, value: string) => {
      data.set(key, value);
    },
    removeItem: (key: string) => {
      data.delete(key);
    },
  };
}

describe("parseRunsView / toRunsViewParams", () => {
  it("falls back to defaults for unknown or empty params", () => {
    expect(parseRunsView(new URLSearchParams())).toEqual(DEFAULT_RUNS_VIEW);
    expect(parseRunsView(new URLSearchParams("status=NOPE&sort=bogus&density=wide"))).toEqual(
      DEFAULT_RUNS_VIEW,
    );
  });

  it("keeps only defaults out of the URL so links stay short", () => {
    expect(toRunsViewParams(DEFAULT_RUNS_VIEW).toString()).toBe("");
    const params = toRunsViewParams({
      status: "FAILED",
      sort: "longest",
      density: "compact",
      query: "  apb ",
    });
    expect(params.get("status")).toBe("FAILED");
    expect(params.get("sort")).toBe("longest");
    expect(params.get("density")).toBe("compact");
    expect(params.get("q")).toBe("apb");
  });

  it("round-trips through the URL and compares trimmed queries", () => {
    const view = { status: "BLOCKED" as const, sort: "status" as const, density: "compact" as const, query: "uart" };
    expect(parseRunsView(toRunsViewParams(view))).toEqual(view);
    expect(sameRunsView(view, { ...view, query: " uart " })).toBe(true);
    expect(sameRunsView(view, { ...view, query: "spi" })).toBe(false);
  });
});

describe("selectRuns", () => {
  const runs = [
    run({ run_id: "a-fifo", design: "fifo", submitted_at: "2026-11-21T00:00:00Z" }),
    run({
      run_id: "b-apb",
      design: "apb",
      status: "FAILED",
      submitted_at: "2026-11-21T01:00:00Z",
      started_at: "2026-11-21T01:00:00Z",
      finished_at: "2026-11-21T01:00:10Z",
    }),
    run({
      run_id: "c-uart",
      design: "uart",
      status: "RUNNING",
      submitted_at: "2026-11-21T02:00:00Z",
      started_at: "2026-11-21T02:00:00Z",
      finished_at: null,
    }),
  ];

  it("filters by status and by a case-insensitive id/design query", () => {
    expect(selectRuns(runs, { ...DEFAULT_RUNS_VIEW, status: "FAILED" }).map((r) => r.run_id)).toEqual([
      "b-apb",
    ]);
    expect(selectRuns(runs, { ...DEFAULT_RUNS_VIEW, query: "UART" }).map((r) => r.run_id)).toEqual([
      "c-uart",
    ]);
    expect(selectRuns(runs, { ...DEFAULT_RUNS_VIEW, query: "nothing" })).toEqual([]);
  });

  it("sorts newest first by default and by status priority on demand", () => {
    expect(selectRuns(runs, DEFAULT_RUNS_VIEW).map((r) => r.run_id)).toEqual([
      "c-uart",
      "b-apb",
      "a-fifo",
    ]);
    expect(selectRuns(runs, { ...DEFAULT_RUNS_VIEW, sort: "status" }).map((r) => r.status)).toEqual([
      "RUNNING",
      "PASSED",
      "FAILED",
    ]);
  });

  it("orders longest first, keeping runs with unparsable timestamps last", () => {
    // 耗时口径与列表页一致：started_at 缺失时回退到 submitted_at；
    // 只有完全无法解析的时间才算“未知”，不能被当成 0 秒参与比较。
    const withUnknown = [
      ...runs,
      run({ run_id: "d-pending", status: "PENDING", started_at: null, submitted_at: "not-a-date" }),
    ];
    const ordered = selectRuns(
      withUnknown,
      { ...DEFAULT_RUNS_VIEW, sort: "longest" },
      Date.parse("2026-11-21T03:00:00Z"),
    );
    expect(ordered[ordered.length - 1]?.run_id).toBe("d-pending");
    // RUNNING 那条从 02:00 到 now 是一小时，排第一。
    expect(ordered[0]?.run_id).toBe("c-uart");
  });
});

describe("saved views", () => {
  it("returns an empty list for missing, broken or unreadable storage", () => {
    expect(readSavedViews(null)).toEqual([]);
    expect(readSavedViews(memoryStorage())).toEqual([]);
    expect(readSavedViews(memoryStorage("{not json"))).toEqual([]);
    expect(readSavedViews(memoryStorage('{"items":[]}'))).toEqual([]);
    expect(
      readSavedViews({
        getItem: () => {
          throw new Error("denied");
        },
      }),
    ).toEqual([]);
  });

  it("adds, replaces by name and removes views", () => {
    const storage = memoryStorage();
    const now = new Date("2026-11-21T00:00:00Z");
    const first = addSavedView(storage, [], "My failures", { ...DEFAULT_RUNS_VIEW, status: "FAILED" }, now);
    expect(first).toHaveLength(1);
    expect(readSavedViews(storage)).toHaveLength(1);

    const replaced = addSavedView(storage, first, "My failures", { ...DEFAULT_RUNS_VIEW, status: "BLOCKED" }, now);
    expect(replaced).toHaveLength(1);
    expect(replaced[0]?.view.status).toBe("BLOCKED");

    expect(removeSavedView(storage, replaced, replaced[0]!.id)).toEqual([]);
    expect(readSavedViews(storage)).toEqual([]);
  });

  it("ignores blank names and tolerates a failing setItem", () => {
    expect(addSavedView(null, [], "   ", DEFAULT_RUNS_VIEW)).toEqual([]);
    const existing: SavedRunsView[] = [];
    const views = addSavedView(
      {
        setItem: () => {
          throw new Error("quota");
        },
        removeItem: () => undefined,
      },
      existing,
      "Nightly",
      DEFAULT_RUNS_VIEW,
    );
    expect(views.map((item) => item.name)).toEqual(["Nightly"]);
  });
});
