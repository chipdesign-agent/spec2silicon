/**
 * 列表页 UI 连线：URL 视图状态、保存视图 chips、两运行对照、limit 保留。
 *
 * 浏览器实测里这几条只验证到“按钮出现”，点击链路靠这里补齐；
 * 纯逻辑（解析/排序/存储上限）已由 lib/runsView.test.ts 覆盖，不重复。
 */
import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiProvider } from "../api/provider";
import type {
  DesignId,
  RunDetail,
  RunRequest,
  RunStatus,
  RunSummary,
  WorkflowOptions,
} from "../api/types";
import { SAVED_VIEWS_KEY } from "../lib/runsView";
import { RunsPage } from "./RunsPage";

const OPTIONS: WorkflowOptions = {
  seed: 20261112,
  timeout_s: 1800,
  max_debug_attempts: 2,
  trace_format: "vcd",
  assertions: true,
  coverage: false,
  formal_tasks: [],
  synth: false,
  schematic: false,
  backend: false,
  pdk_id: null,
};

function request(design: DesignId, seed: number): RunRequest {
  return {
    design,
    requirement: `${design} under test`,
    rtl: { kind: "registered" },
    spec_source: "registered",
    llm_mode: null,
    options: { ...OPTIONS, seed },
  };
}

interface Seed {
  run_id: string;
  status: RunStatus;
  design: DesignId;
  submitted_at: string;
  counts: string;
  artifact_count: number;
  seed?: number;
}

const SEEDS: readonly Seed[] = [
  {
    run_id: "v2-alpha-01",
    status: "PASSED",
    design: "fifo",
    submitted_at: "2026-11-20T10:00:00Z",
    counts: "7/0/0",
    artifact_count: 21,
    seed: 20261112,
  },
  {
    run_id: "v2-beta-02",
    status: "FAILED",
    design: "apb",
    submitted_at: "2026-11-20T09:00:00Z",
    counts: "1/1/0",
    artifact_count: 7,
    seed: 7,
  },
  {
    run_id: "v2-gamma-03",
    status: "PASSED",
    design: "uart",
    submitted_at: "2026-11-20T08:00:00Z",
    counts: "1/0/0",
    artifact_count: 9,
    seed: 20261112,
  },
];

function summaryOf(seed: Seed): RunSummary {
  return {
    run_id: seed.run_id,
    design: seed.design,
    status: seed.status,
    submitted_at: seed.submitted_at,
    started_at: seed.submitted_at,
    finished_at: seed.status === "PASSED" || seed.status === "FAILED" ? "2026-11-20T11:00:00Z" : null,
    isolation: {},
    artifact_count: seed.artifact_count,
    counts: seed.counts,
  };
}

function detailOf(seed: Seed): RunDetail {
  return {
    ...summaryOf(seed),
    request: request(seed.design, seed.seed ?? OPTIONS.seed),
    // 没有报告：对照面板应如实说“阶段无法比较”，而不是编造 PASSED。
    report: null,
    report_artifact: null,
    errors: [],
    history: [],
    artifacts: [],
  };
}

const DETAIL_BY_ID = new Map(SEEDS.map((seed) => [seed.run_id, detailOf(seed)]));

function jsonResponse(body: unknown): Response {
  return {
    ok: true,
    status: 200,
    statusText: "OK",
    headers: new Headers({ "content-type": "application/json" }),
    json: async () => body,
    blob: async () => new Blob([]),
  } as unknown as Response;
}

function stubApi() {
  const calls: string[] = [];
  const mock = vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input);
    calls.push(url);
    const match = /\/v2\/runs\/([^/?]+)$/.exec(url);
    if (match) {
      const detail = DETAIL_BY_ID.get(decodeURIComponent(match[1] ?? ""));
      if (!detail) {
        return {
          ok: false,
          status: 404,
          statusText: "Not Found",
          headers: new Headers({ "content-type": "application/json" }),
          json: async () => ({ code: "RUN_NOT_FOUND", message: "missing run" }),
          blob: async () => new Blob([]),
        } as unknown as Response;
      }
      return jsonResponse(detail);
    }
    return jsonResponse({ items: SEEDS.map(summaryOf), total: SEEDS.length });
  });
  vi.stubGlobal("fetch", mock);
  return calls;
}

function LocationProbe() {
  const location = useLocation();
  return <div data-testid="location">{location.search}</div>;
}

function renderPage(initial = "/runs") {
  return render(
    <ApiProvider>
      <MemoryRouter initialEntries={[initial]}>
        <RunsPage />
        <LocationProbe />
      </MemoryRouter>
    </ApiProvider>,
  );
}

function currentSearch(): string {
  return screen.getByTestId("location").textContent ?? "";
}

function currentParams(): URLSearchParams {
  return new URLSearchParams(currentSearch());
}

function statusSelect(): HTMLSelectElement {
  return screen.getByLabelText(/^Status/) as HTMLSelectElement;
}

function sortSelect(): HTMLSelectElement {
  return screen.getByLabelText(/^Sort/) as HTMLSelectElement;
}

describe("RunsPage", () => {
  beforeEach(() => {
    stubApi();
  });

  it("mirrors the status filter into the URL and narrows the rows", async () => {
    renderPage();
    await screen.findByText("3 of 3 loaded");

    fireEvent.change(statusSelect(), { target: { value: "FAILED" } });

    expect(currentParams().get("status")).toBe("FAILED");
    expect(screen.getByText("1 of 3 loaded")).toBeTruthy();
    expect(screen.getByText("v2-beta-02")).toBeTruthy();
    expect(screen.queryByText("v2-alpha-01")).toBeNull();
  });

  it("saves the current view, re-applies it from the chip, then removes it", async () => {
    renderPage();
    await screen.findByText("3 of 3 loaded");
    fireEvent.change(statusSelect(), { target: { value: "FAILED" } });

    fireEvent.click(screen.getByRole("button", { name: "Save current view" }));
    fireEvent.change(screen.getByRole("textbox", { name: "View name" }), {
      target: { value: "Failures" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(screen.getByRole("button", { name: "Failures" })).toBeTruthy();
    const stored = localStorage.getItem(SAVED_VIEWS_KEY) ?? "";
    expect(stored).toContain("Failures");
    expect(stored).toContain("FAILED");

    // 切回默认视图后，chip 应能把 status=FAILED 重新套回来。
    fireEvent.change(statusSelect(), { target: { value: "ALL" } });
    expect(currentParams().get("status")).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Failures" }));
    expect(currentParams().get("status")).toBe("FAILED");
    expect(screen.getByText("1 of 3 loaded")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Remove saved view Failures" }));
    expect(screen.queryByRole("button", { name: "Failures" })).toBeNull();
    expect(localStorage.getItem(SAVED_VIEWS_KEY) ?? "").not.toContain("Failures");
  });

  it("compares exactly two selected runs without inferring a verdict", async () => {
    renderPage();
    await screen.findByText("3 of 3 loaded");

    const compareButton = screen.getByRole("button", { name: "Compare (0/2)" });
    expect((compareButton as HTMLButtonElement).disabled).toBe(true);

    fireEvent.click(screen.getByRole("checkbox", { name: "Select v2-alpha-01" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Select v2-beta-02" }));

    expect(screen.getByRole("button", { name: "Compare (2/2)" })).toBeTruthy();

    // 第三个勾选应被拒绝：上限固定为 2，不静默替换已选的运行。
    fireEvent.click(screen.getByRole("checkbox", { name: "Select v2-gamma-03" }));
    expect(screen.getByRole("button", { name: "Compare (2/2)" })).toBeTruthy();
    expect(
      (screen.getByRole("checkbox", { name: "Select v2-gamma-03" }) as HTMLInputElement).checked,
    ).toBe(false);

    fireEvent.click(screen.getByRole("button", { name: "Compare (2/2)" }));

    const panel = await screen.findByRole("region", { name: "Run comparison" });
    await within(panel).findByText(
      "Neither run has a stored report, so no stage results can be compared.",
    );
    expect(within(panel).getByText(/No pass\/fail inference is applied here/)).toBeTruthy();
    // seed 不同 → 至少一行被标成差异；对照只陈事实，不改判 PASS/FAIL。
    expect(panel.querySelectorAll("tr.compare-diff").length).toBeGreaterThan(0);
  });

  it("keeps the loaded limit when the view changes", async () => {
    const calls = stubApi();
    renderPage("/runs?limit=100&status=FAILED");
    await screen.findByText("1 of 3 loaded");

    expect(calls.some((url) => url.endsWith("/v2/runs?limit=100"))).toBe(true);

    fireEvent.change(sortSelect(), { target: { value: "longest" } });

    const params = currentParams();
    expect(params.get("sort")).toBe("longest");
    expect(params.get("status")).toBe("FAILED");
    expect(params.get("limit")).toBe("100");
  });
});
