/**
 * v2 只读画布：无报告不画、端口从目录回退、文件按钮把文件交给 RTL 页签。
 */
import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";

import type { ApiClient } from "../../api/client";
import type { ArtifactRef, DesignSpec, RunDetail, WorkflowReport } from "../../api/types";
import { V2CanvasPanel } from "./V2CanvasPanel";

const RUN_ID = "v2-20260101T000000Z-abcdef12";

const RTL: ArtifactRef = {
  run_id: RUN_ID,
  name: "fifo_v2_rtl",
  version: 1,
  filename: "fifo.sv",
  checksum: `sha256:${"a".repeat(64)}`,
  size_bytes: 77,
  media_type: "text/plain; charset=utf-8",
  kind: "RTL",
  phase: null,
  created_at: "2026-01-01T00:00:00Z",
  duplicate_of: null,
};

const SPEC: DesignSpec = {
  design: "fifo",
  title: "Sync FIFO",
  version: 1,
  parameters: { DEPTH: 16 },
  ports: [
    { name: "clk", direction: "input", width: 1 },
    { name: "dout", direction: "output", width: 8 },
  ],
  functional_requirements: [],
  corner_cases: [],
  reset_strategy: "sync active-high",
  clocking: "single clock",
};

function runWith(report: WorkflowReport | null): RunDetail {
  return {
    run_id: RUN_ID,
    design: "fifo",
    report,
  } as unknown as RunDetail;
}

function report(overrides: Partial<WorkflowReport> = {}): WorkflowReport {
  return {
    schema_version: 2,
    run_id: RUN_ID,
    design: "fifo",
    status: "PASSED",
    simulation_status: "PASSED",
    signoff: false,
    options: {},
    request: RTL,
    specification: null,
    rtl: RTL,
    dependency_manifest: null,
    stages: [
      {
        stage: "visible",
        status: "PASSED",
        attempt: 0,
        rtl_checksum: RTL.checksum,
        reason_code: null,
        artifacts: [],
        simulation: { suite: "visible" },
        formal_tasks: [],
        eda: null,
      },
      {
        stage: "mutation",
        status: "PENDING",
        attempt: 0,
        rtl_checksum: null,
        reason_code: null,
        artifacts: [],
        simulation: null,
        formal_tasks: [],
        eda: null,
      },
    ],
    ...overrides,
  } as unknown as WorkflowReport;
}

function fakeClient(): ApiClient {
  return {
    designConfiguration: vi.fn(async () => ({ specification: SPEC })),
    fetchArtifact: vi.fn(),
  } as unknown as ApiClient;
}

function renderPanel(run: RunDetail, client: ApiClient = fakeClient()) {
  const onOpenRtl = vi.fn();
  const onOpenEvidence = vi.fn();
  const onOpenArtifacts = vi.fn();
  render(
    <MemoryRouter>
      <V2CanvasPanel
        client={client}
        run={run}
        onOpenRtl={onOpenRtl}
        onOpenEvidence={onOpenEvidence}
        onOpenArtifacts={onOpenArtifacts}
      />
    </MemoryRouter>,
  );
  return { client, onOpenRtl, onOpenEvidence, onOpenArtifacts };
}

describe("V2CanvasPanel", () => {
  it("draws nothing without an archived report", () => {
    const { client } = renderPanel(runWith(null));
    expect(screen.getByText(/no archived report yet/i)).toBeTruthy();
    expect(screen.queryByText("Structure")).toBeNull();
    expect(client.designConfiguration).not.toHaveBeenCalled();
  });

  it("projects declared ports, marks PENDING as not run, and opens the candidate RTL", async () => {
    const { onOpenRtl } = renderPanel(runWith(report()));

    expect(await screen.findByText("clk")).toBeTruthy();
    expect(screen.getByText("dout")).toBeTruthy();
    expect(screen.getByText("declared only")).toBeTruthy();
    // PENDING 阶段显示 not run，不是 passed。
    expect(screen.getByText("not run")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Open evidence" }));
    fireEvent.click(screen.getByRole("button", { name: "fifo.sv" }));
    expect(onOpenRtl).toHaveBeenCalledWith("fifo.sv", null);
  });

  it("labels the design catalogue fallback when the report has no specification artifact", async () => {
    renderPanel(runWith(report()));
    expect(
      await screen.findByText(/current design catalogue and may differ/i),
    ).toBeTruthy();
  });

  it("explains attempts, folds absent identity fields and links to the editable Canvas", async () => {
    renderPanel(runWith(report()));

    expect((await screen.findAllByText(/attempt 1/)).length).toBeGreaterThan(0);
    expect(screen.getByText("Identity details")).toBeTruthy();
    // 空摘要不渲染成 "none"，而是整行省略。
    expect(screen.queryByText("none")).toBeNull();
    const link = screen.getByRole("link", { name: "Draw or edit this design" });
    expect(link.getAttribute("href")).toBe("/canvas?design=fifo");
  });
});
