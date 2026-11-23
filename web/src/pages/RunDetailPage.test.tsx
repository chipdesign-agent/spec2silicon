/**
 * 详情页 RTL 页签：``?tab=rtl&line=2`` 初次加载必须保留锚点并标记目标行；
 * 切到别的页签再回来，锚点仍应生效。
 *
 * 另一组用例覆盖 ``?signal=``：信号只做文本匹配，页面不得把它说成失败位置；
 * 波形页的 `Find in RTL` 必须切回 rtl 而不动 signal。
 */
import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiProvider } from "../api/provider";
import type { ArtifactRef, RunDetail, StageResult, WorkflowOptions } from "../api/types";
import { RunDetailPage } from "./RunDetailPage";

const RUN_ID = "run-rtl-01";
const SOURCE = "module fifo;\n  wire empty;\nendmodule\n";

const RTL: ArtifactRef = {
  run_id: RUN_ID,
  name: "fifo_v2_rtl",
  version: 1,
  filename: "fifo.sv",
  checksum: `sha256:${"a".repeat(64)}`,
  size_bytes: 40,
  media_type: "text/plain",
  kind: "RTL",
  phase: null,
  created_at: "2026-11-21T00:00:00Z",
  duplicate_of: null,
};

const OPTIONS: WorkflowOptions = {
  seed: 20261112,
  timeout_s: 1800,
  max_debug_attempts: 2,
  trace_format: "none",
  assertions: false,
  coverage: false,
  formal_tasks: [],
  synth: false,
  schematic: false,
  backend: false,
  pdk_id: null,
};

const DETAIL: RunDetail = {
  run_id: RUN_ID,
  design: "fifo",
  status: "PASSED",
  submitted_at: "2026-11-21T00:00:00Z",
  started_at: "2026-11-21T00:00:01Z",
  finished_at: "2026-11-21T00:00:05Z",
  isolation: {},
  artifact_count: 2,
  counts: "7/0/0",
  request: null,
  report: {
    schema_version: 2,
    run_id: RUN_ID,
    design: "fifo",
    status: "PASSED",
    simulation_status: "PASSED",
    signoff: false,
    options: OPTIONS,
    request: RTL,
    specification: null,
    rtl: RTL,
    dependency_manifest: null,
    stages: [],
  },
  report_artifact: null,
  errors: [],
  history: [],
  artifacts: [],
};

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

/** 带 visible 波形的报告：用于“有没有波形”与 Show in waveform 的跳转。 */
const SIM_STAGE = {
  stage: "visible",
  status: "PASSED",
  attempt: 1,
  rtl_checksum: null,
  reason_code: null,
  artifacts: [],
  simulation: {
    results_xml: RTL,
    execution: RTL,
    tests: 7,
    failures: 0,
    skipped: 0,
    expected_tests: 7,
    exit_code: 0,
    timed_out: false,
    failure_window: null,
    waveform: RTL,
  },
  formal_tasks: [],
  eda: null,
} as unknown as StageResult;

const DETAIL_WITH_SIM: RunDetail = {
  ...DETAIL,
  report: DETAIL.report ? { ...DETAIL.report, stages: [SIM_STAGE] } : null,
};

function stubApi(body: RunDetail = DETAIL): void {
  const mock = vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input);
    if (url.includes("/artifacts/fifo_v2_rtl")) {
      return {
        ok: true,
        status: 200,
        statusText: "OK",
        headers: new Headers({ "content-type": "text/plain" }),
        json: async () => ({}),
        blob: async () => new Blob([SOURCE], { type: "text/plain" }),
      } as unknown as Response;
    }
    if (url.includes("/artifacts/fifo_v2_failure_context")) {
      return {
        ok: true,
        status: 200,
        statusText: "OK",
        headers: new Headers({ "content-type": "application/json" }),
        json: async () => ({}),
        blob: async () =>
          new Blob([JSON.stringify(FAILURE_WINDOW)], { type: "application/json" }),
      } as unknown as Response;
    }
    return jsonResponse(body);
  });
  vi.stubGlobal("fetch", mock);
}

function LocationProbe() {
  const location = useLocation();
  return <div data-testid="location">{location.search}</div>;
}

function renderPage(initial: string) {
  return render(
    <ApiProvider>
      <MemoryRouter initialEntries={[initial]}>
        <Routes>
          <Route path="/runs/:runId" element={<RunDetailPage />} />
        </Routes>
        <LocationProbe />
      </MemoryRouter>
    </ApiProvider>,
  );
}

function currentParams(): URLSearchParams {
  return new URLSearchParams(screen.getByTestId("location").textContent ?? "");
}

describe("RunDetailPage RTL tab", () => {
  beforeEach(() => {
    stubApi();
  });

  it("keeps the line anchor and marks the target line on first load", async () => {
    renderPage(`/runs/${RUN_ID}?tab=rtl&line=2`);

    expect(await screen.findByText("Line 2 of 3")).toBeTruthy();
    expect(currentParams().get("tab")).toBe("rtl");
    expect(currentParams().get("line")).toBe("2");

    const target = screen.getByText("wire empty;").closest("li");
    expect(target?.getAttribute("aria-current")).toBe("true");
  });

  it("keeps the anchor across a round trip through another tab", async () => {
    renderPage(`/runs/${RUN_ID}?tab=rtl&line=2`);
    await screen.findByText("Line 2 of 3");

    fireEvent.click(screen.getByRole("button", { name: "Activity" }));
    expect(currentParams().get("tab")).toBe("activity");
    expect(currentParams().get("line")).toBe("2");

    fireEvent.click(screen.getByRole("button", { name: "RTL" }));
    expect(await screen.findByText("Line 2 of 3")).toBeTruthy();
    expect(currentParams().get("tab")).toBe("rtl");
  });
});

describe("RunDetailPage signal link", () => {
  beforeEach(() => {
    stubApi();
  });

  it("maps a linked signal to a text-match line without writing a line param", async () => {
    renderPage(`/runs/${RUN_ID}?tab=rtl&signal=fifo.empty`);

    expect(await screen.findByText("Line 2 of 3")).toBeTruthy();
    expect(screen.getByText(/Text match, not elaboration/)).toBeTruthy();
    expect(screen.getByRole("button", { name: "L2 · wire" })).toBeTruthy();
    // 链接本身不伪造行号：?line= 只有用户点候选行时才会写。
    expect(currentParams().get("signal")).toBe("fifo.empty");
    expect(currentParams().get("line")).toBeNull();
  });

  it("hides the waveform jump when the report carries no waveform", async () => {
    renderPage(`/runs/${RUN_ID}?tab=rtl&signal=fifo.empty`);
    await screen.findByText(/Text match, not elaboration/);

    expect(screen.queryByRole("button", { name: "Show in waveform" })).toBeNull();
  });

  it("switches to the evidence tab and keeps the signal", async () => {
    stubApi(DETAIL_WITH_SIM);
    renderPage(`/runs/${RUN_ID}?tab=rtl&signal=fifo.empty`);

    fireEvent.click(await screen.findByRole("button", { name: "Show in waveform" }));

    expect(currentParams().get("tab")).toBe("evidence");
    expect(currentParams().get("signal")).toBe("fifo.empty");
  });
});

/** 测试侧失败窗口：只在最后一个采样（失败 cycle）里给出公开信号。 */
const FAILURE_WINDOW = {
  schema_version: 1,
  visibility: "visible",
  source: "test_recorder",
  failure_kind: "SIMULATION_MISMATCH",
  failure_cycle: 3,
  samples: [{ cycle: 3, domain: "main", signals: { wr_en: 1, empty: 0 } }],
};

const WINDOW_REF: ArtifactRef = {
  ...RTL,
  name: "fifo_v2_failure_context",
  filename: "failure_context.json",
  media_type: "application/json",
  kind: "REPORT",
};

/** 失败阶段：报告里只有计数与失败窗口，没有任何源码行号字段。 */
const FAILED_STAGE = {
  ...SIM_STAGE,
  status: "FAILED",
  reason_code: "SIMULATION_MISMATCH",
  simulation: {
    ...SIM_STAGE.simulation,
    failures: 1,
    failure_window: WINDOW_REF,
    waveform: null,
  },
} as unknown as StageResult;

const FAILED = {
  ...DETAIL,
  status: "FAILED",
  counts: "7/1/0",
  report: DETAIL.report
    ? {
        ...DETAIL.report,
        status: "FAILED",
        simulation_status: "FAILED",
        stages: [FAILED_STAGE],
      }
    : null,
} as unknown as RunDetail;

describe("RunDetailPage failure → RTL link", () => {
  beforeEach(() => {
    stubApi(FAILED);
  });

  it("opens the RTL tab without inventing a line anchor", async () => {
    renderPage(`/runs/${RUN_ID}?tab=failures`);

    expect(await screen.findByText(/no source line for a failure/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Open RTL editor" }));

    expect(currentParams().get("tab")).toBe("rtl");
    expect(currentParams().get("line")).toBeNull();
    expect(await screen.findByText("wire empty;")).toBeTruthy();
  });

  it("turns failure-window signals into text-match jumps", async () => {
    renderPage(`/runs/${RUN_ID}?tab=failures`);

    const signal = await screen.findByRole("button", { name: "empty" });
    expect(screen.getByRole("button", { name: "wr_en" })).toBeTruthy();
    expect(screen.getByText(/text match in RTL, not a failure location/)).toBeTruthy();
    fireEvent.click(signal);

    expect(currentParams().get("tab")).toBe("rtl");
    expect(currentParams().get("signal")).toBe("empty");
    expect(currentParams().get("line")).toBeNull();
    expect(await screen.findByText("Line 2 of 3")).toBeTruthy();
  });

  it("keeps the edit-and-rerun form on the RTL tab for a terminal run", async () => {
    renderPage(`/runs/${RUN_ID}?tab=rtl`);

    expect(await screen.findByText("Fix and re-run")).toBeTruthy();
    expect(screen.getByRole("button", { name: /Re-run from design/ })).toBeTruthy();
  });
});

/** 续跑报告：只含 verify 及其后，必须与全量 PASSED 区分开。 */
const RESUMED: RunDetail = {
  ...DETAIL,
  report: DETAIL.report
    ? {
        ...DETAIL.report,
        resumed_from: {
          base_run_id: "run-base-01",
          stage: "verify",
          base_report: RTL,
          base_rtl_checksum: RTL.checksum,
          rtl_overridden: false,
        },
      }
    : null,
};

describe("RunDetailPage partial resume", () => {
  it("marks a resumed report as partial and links back to the base run", async () => {
    stubApi(RESUMED);
    renderPage(`/runs/${RUN_ID}`);

    expect(await screen.findByTitle(/Partial report/)).toBeTruthy();
    expect(screen.getByText("Resumed from")).toBeTruthy();
    // 页头事实行与 Verdict 说明都指向 base run：两处都必须存在，不靠唯一性断言。
    const links = screen.getAllByRole("link", { name: "run-base-01" });
    expect(links.length).toBeGreaterThan(0);
    expect(links.every((link) => link.getAttribute("href") === "/runs/run-base-01")).toBe(true);
    expect(document.body.textContent).toContain(
      "Partial report: this run executed only stages from",
    );
  });

  it("shows no partial badge for a full run", async () => {
    stubApi(DETAIL);
    renderPage(`/runs/${RUN_ID}`);

    await screen.findByText(/Verdict/);
    expect(screen.queryByTitle(/Partial report/)).toBeNull();
  });
});
