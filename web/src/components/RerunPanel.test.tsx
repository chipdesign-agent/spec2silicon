/**
 * 续跑面板：入口阶段的前置条件与提交载荷必须与服务端 ``prepare_resume`` 对齐。
 *
 * 这里只验前端行为：base 证据不足时不允许 verify / eda 入口；改 RTL 只能从
 * design 入口提交 inline；提交时只发 stage / rtl / options，不发任何规格引用。
 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";

import type { ApiClient, ArtifactHandle } from "../api/client";
import type {
  ArtifactRef,
  RerunRequest,
  RunDetail,
  RunRequest,
  StageName,
  StageResult,
  StageStatus,
  WorkflowOptions,
} from "../api/types";
import { RerunPanel } from "./RerunPanel";

const RUN_ID = "run-base";
const CHECKSUM = `sha256:${"a".repeat(64)}`;
const OTHER_CHECKSUM = `sha256:${"b".repeat(64)}`;
const SOURCE = "module fifo;\nendmodule\n";

function artifact(name: string, kind: ArtifactRef["kind"]): ArtifactRef {
  return {
    run_id: RUN_ID,
    name,
    version: 1,
    filename: `${name}.json`,
    checksum: CHECKSUM,
    size_bytes: 10,
    media_type: "application/json",
    kind,
    phase: null,
    created_at: "2026-11-21T00:00:00Z",
    duplicate_of: null,
  };
}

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

const REQUEST: RunRequest = {
  design: "fifo",
  requirement: "A synchronous FIFO with full and empty flags.",
  rtl: { kind: "registered" },
  spec_source: "registered",
  llm_mode: null,
  options: OPTIONS,
};

function stage(name: StageName, status: StageStatus, checksum: string | null): StageResult {
  return {
    stage: name,
    status,
    attempt: 1,
    rtl_checksum: checksum,
    reason_code: null,
    artifacts: [],
    simulation: null,
    formal_tasks: [],
    eda: null,
  };
}

/** 默认 fixture：lint 与公开/隐藏仿真都通过，且证据绑定在同一份 RTL 上。 */
function detail(hiddenChecksum: string = CHECKSUM): RunDetail {
  return {
    run_id: RUN_ID,
    design: "fifo",
    status: "PASSED",
    submitted_at: "2026-11-21T00:00:00Z",
    started_at: "2026-11-21T00:00:01Z",
    finished_at: "2026-11-21T00:00:05Z",
    isolation: {},
    artifact_count: 4,
    counts: "7/0/0",
    request: REQUEST,
    report: {
      schema_version: 2,
      run_id: RUN_ID,
      design: "fifo",
      status: "PASSED",
      simulation_status: "PASSED",
      signoff: false,
      options: OPTIONS,
      request: artifact("fifo_v2_request", "REPORT"),
      specification: artifact("fifo_v2_spec", "SPEC"),
      rtl: artifact("fifo_v2_rtl", "RTL"),
      dependency_manifest: artifact("fifo_v2_dependencies", "ENVIRONMENT"),
      stages: [
        stage("lint", "PASSED", CHECKSUM),
        stage("visible", "PASSED", CHECKSUM),
        stage("hidden", "PASSED", hiddenChecksum),
      ],
    },
    report_artifact: null,
    errors: [],
    history: [],
    artifacts: [],
  };
}

const NEXT: RunDetail = { ...detail(), run_id: "v2-next" };

/** 开两个工具阶段：用来验证 eda 入口能把本次实跑收窄到其中一部分。 */
function edaDetail(): RunDetail {
  const base = detail();
  const options: WorkflowOptions = { ...OPTIONS, coverage: true, synth: true };
  return base.report ? { ...base, report: { ...base.report, options } } : base;
}

/** 两个不同文件名的 RTL：面板必须关掉内联编辑，而不是只改其中一个。 */
function multiFileDetail(): RunDetail {
  const base = detail();
  if (!base.report) {
    return base;
  }
  const extra: ArtifactRef = {
    ...artifact("fifo_v2_pkg", "RTL"),
    filename: "fifo_pkg.sv",
  };
  return {
    ...base,
    report: {
      ...base.report,
      stages: [{ ...stage("visible", "PASSED", CHECKSUM), artifacts: [extra] }, ...base.report.stages],
    },
  };
}

function fakeClient(rtlText: string = SOURCE) {
  const rerunRun = vi.fn(
    async (_runId: string, _payload: RerunRequest): Promise<RunDetail> => NEXT,
  );
  const fetchArtifact = vi.fn(
    async (_runId: string, _artifact: ArtifactHandle) => ({
      blob: new Blob([rtlText], { type: "text/plain" }),
      filename: "fifo.sv",
      checksum: CHECKSUM,
      version: "1",
    }),
  );
  return { client: { rerunRun, fetchArtifact } as unknown as ApiClient, rerunRun, fetchArtifact };
}

function LocationProbe() {
  const location = useLocation();
  return <div data-testid="location">{location.pathname}</div>;
}

function renderPanel(client: ApiClient, run: RunDetail) {
  return render(
    <MemoryRouter initialEntries={[`/runs/${RUN_ID}`]}>
      <Routes>
        <Route path={`/runs/${RUN_ID}`} element={<RerunPanel client={client} run={run} />} />
        <Route path="/runs/:runId" element={<LocationProbe />} />
      </Routes>
    </MemoryRouter>,
  );
}

function entryStage(): HTMLSelectElement {
  return screen.getByRole("combobox", { name: "Entry stage" }) as HTMLSelectElement;
}

function submitButton(label: string): HTMLButtonElement {
  return screen.getByRole("button", { name: label }) as HTMLButtonElement;
}

describe("RerunPanel", () => {
  it("submits only the entry stage and options when simulation already passed", async () => {
    const { client, rerunRun } = fakeClient();
    renderPanel(client, detail());

    const button = submitButton("Re-run from verify");
    expect(button.disabled).toBe(false);
    fireEvent.click(button);

    await waitFor(() => expect(screen.getByTestId("location").textContent).toBe("/runs/v2-next"));
    expect(rerunRun).toHaveBeenCalledWith(RUN_ID, {
      stage: "verify",
      rtl: null,
      options: expect.objectContaining({ seed: 20261112, trace_format: "none" }),
    });
  });

  it("blocks verify when simulation evidence belongs to another RTL", () => {
    renderPanel(fakeClient().client, detail(OTHER_CHECKSUM));

    // 默认入口会退回 design；手动切到 verify 才能看到阻塞原因。
    fireEvent.change(entryStage(), { target: { value: "verify" } });

    expect(screen.getByText(/Public and hidden simulation did not pass/)).toBeTruthy();
    expect(submitButton("Re-run from verify").disabled).toBe(true);
  });

  it("loads the stored RTL and submits it inline from the design entry", async () => {
    const { client, rerunRun, fetchArtifact } = fakeClient();
    renderPanel(client, detail());

    fireEvent.change(entryStage(), { target: { value: "design" } });
    fireEvent.click(screen.getByRole("radio", { name: "edit RTL" }));

    const box = screen.getByRole("textbox", { name: /Inline RTL/ }) as HTMLTextAreaElement;
    await waitFor(() => expect(box.value).toBe(SOURCE));
    expect(fetchArtifact).toHaveBeenCalledWith(RUN_ID, expect.objectContaining({ name: "fifo_v2_rtl" }));

    fireEvent.change(box, { target: { value: `${SOURCE}// patched\n` } });
    fireEvent.click(submitButton("Re-run from design"));

    await waitFor(() => expect(rerunRun).toHaveBeenCalledTimes(1));
    const payload = rerunRun.mock.calls[0]?.[1];
    expect(payload).toMatchObject({
      stage: "design",
      rtl: { kind: "inline", text: `${SOURCE}// patched\n` },
    });
  });

  it("never offers RTL edits for non-design entries", () => {
    renderPanel(fakeClient().client, detail());

    expect(screen.queryByRole("radio", { name: "edit RTL" })).toBeNull();
    expect(screen.getByText(/RTL cannot be changed from this entry/)).toBeTruthy();
  });

  it("shows the inherited requirement read-only and links to the clone page", () => {
    renderPanel(fakeClient().client, detail());

    expect(screen.getByText(REQUEST.requirement)).toBeTruthy();
    expect(
      screen.getByText(/The requirement and specification cannot be edited here/),
    ).toBeTruthy();

    const link = screen.getByRole("link", {
      name: "Edit requirement and start a new run",
    }) as HTMLAnchorElement;
    expect(link.getAttribute("href")).toBe(`/runs/new?from=${RUN_ID}&design=fifo`);
  });

  it("narrows an eda re-run to the checked tool stages", async () => {
    const { client, rerunRun } = fakeClient();
    renderPanel(client, edaDetail());

    fireEvent.change(entryStage(), { target: { value: "eda" } });
    const coverage = screen.getByRole("checkbox", { name: "coverage" }) as HTMLInputElement;
    const synth = screen.getByRole("checkbox", { name: "synth" }) as HTMLInputElement;
    expect(coverage.checked).toBe(true);
    expect(synth.checked).toBe(true);

    fireEvent.click(synth);
    fireEvent.click(submitButton("Re-run from eda"));

    await waitFor(() => expect(rerunRun).toHaveBeenCalledTimes(1));
    expect(rerunRun.mock.calls[0]?.[1]).toMatchObject({
      stage: "eda",
      eda_stages: ["coverage"],
      rtl: null,
    });
  });

  it("blocks an eda re-run when every tool stage is unchecked", () => {
    renderPanel(fakeClient().client, edaDetail());

    fireEvent.change(entryStage(), { target: { value: "eda" } });
    fireEvent.click(screen.getByRole("checkbox", { name: "coverage" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "synth" }));

    expect(screen.getByText(/Select at least one EDA stage/)).toBeTruthy();
    expect(submitButton("Re-run from eda").disabled).toBe(true);
  });

  it("disables inline editing when the run references more than one RTL file", () => {
    renderPanel(fakeClient().client, multiFileDetail());

    fireEvent.change(entryStage(), { target: { value: "design" } });
    expect((screen.getByRole("radio", { name: "edit RTL" }) as HTMLInputElement).disabled).toBe(
      true,
    );
    expect(screen.getByText(/references more than one RTL file/)).toBeTruthy();
    expect(screen.getByText(/fifo_v2_pkg/)).toBeTruthy();
  });

  it("states the single-file and 64 KiB limits next to the editor", () => {
    renderPanel(fakeClient().client, detail());

    fireEvent.change(entryStage(), { target: { value: "design" } });
    expect(screen.getByText(/Single file, up to 65536 bytes/)).toBeTruthy();
  });
});
