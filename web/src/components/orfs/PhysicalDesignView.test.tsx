/**
 * 物理设计产物视图：只列真实归档，缺正文就明说画不出来。
 *
 * 这一组断言钉住诚实边界：
 * 1. 「没有报告」「报告里一条没归档」「有名单」是三种不同状态，不能共用一句空话；
 * 2. 名单条目必须原样来自后端字典键，字段缺省显示「—」而不是 0；
 * 3. 无 WebGL 时必须显式报「3D 不可用」，不得画出占位版图。
 */
import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";

import type { OrfsArtifactView } from "../../api/orfs";
import type { WorkspaceClient } from "../../api/workspace";
import { I18nProvider } from "../../i18n/I18nContext";
import { PhysicalDesignView } from "./PhysicalDesignView";

/** 只用来满足 props：本组测试不断言下载结果，所以给一个永不 resolve 的桩。 */
const hangingApi = { orfsArtifact: () => new Promise(() => {}) } as unknown as WorkspaceClient;

function artifact(overrides: Partial<OrfsArtifactView> = {}): OrfsArtifactView {
  return {
    name: "6_final.gds",
    checksum: `sha256:${"a".repeat(64)}`,
    filename: "6_final.gds",
    version: 1,
    size_bytes: 204_857,
    media_type: "application/octet-stream",
    kind: "backend",
    ...overrides,
  };
}

function renderView(props: {
  artifacts: readonly OrfsArtifactView[] | null;
  pending?: boolean;
  error?: unknown;
  runId?: string;
}) {
  const { runId = "run-1", ...rest } = props;
  return render(
    <I18nProvider initialLang="en">
      <PhysicalDesignView api={hangingApi} runId={runId} {...rest} />
    </I18nProvider>,
  );
}

it("says the inventory is still being read while the flow runs", () => {
  renderView({ artifacts: null, pending: true });
  expect(screen.getByText("Reading the artifact inventory…")).toBeTruthy();
  expect(screen.queryByText("This run archived no artifacts, so there is nothing to view.")).toBeNull();
});

it("does not report an empty inventory for a run that produced no report", () => {
  renderView({ artifacts: null });
  // 措辞与上方 PPA 面板的“没有报告”刻意不同：同一屏出现两句相同的话会被读成两个独立结论。
  expect(screen.getByText("No artifact inventory yet — this run has not produced a report.")).toBeTruthy();
  expect(screen.queryByText("Reading the artifact inventory…")).toBeNull();
  expect(screen.queryByText("This run archived no artifacts, so there is nothing to view.")).toBeNull();
});

it("states plainly when the report carries no artifacts", () => {
  renderView({ artifacts: [] });
  expect(screen.getByText("This run archived no artifacts, so there is nothing to view.")).toBeTruthy();
  expect(screen.queryByRole("table")).toBeNull();
});

it("lists the archive keys verbatim and counts layout bodies", () => {
  renderView({
    artifacts: [
      artifact({ name: "6_report.json", media_type: "application/json", size_bytes: 512 }),
      artifact({ name: "6_final.gds" }),
      artifact({ name: "6_final.def", size_bytes: 48_221 }),
      artifact({ name: "fifo.sv", media_type: "text/x-systemverilog", size_bytes: 1_890 }),
    ],
  });

  expect(screen.getByText("4 archived entries · 2 of them are layout bodies (GDS / DEF / ODB).")).toBeTruthy();
  for (const name of ["6_final.gds", "6_final.def", "6_report.json", "fifo.sv"]) {
    expect(screen.getByText(name)).toBeTruthy();
  }
  // 有版本与媒体类型时原样显示，不做单位猜测；四条归档都是 v1，所以按数量核对。
  expect(screen.getAllByText("v0001")).toHaveLength(4);
  expect(screen.getByText("application/json")).toBeTruthy();
  expect(screen.getByText("200.1 KiB")).toBeTruthy();
  expect(screen.getByText("512 B")).toBeTruthy();
});

it("renders absent reference fields as unknown instead of zero", () => {
  // 历史归档可能只带 checksum；这里 version/size/media 必须是「—」而不是 0 或空。
  renderView({ artifacts: [artifact({ filename: null, version: null, size_bytes: null, media_type: null })] });

  expect(screen.getByText("6_final.gds")).toBeTruthy();
  const dashes = screen.getAllByText("—");
  expect(dashes.length).toBeGreaterThanOrEqual(3);
  expect(screen.queryByText("0 B")).toBeNull();
});

it("keeps unclassified archive keys under Other rather than dropping them", () => {
  renderView({ artifacts: [artifact({ name: "orfs_finish_execution", media_type: "text/plain" })] });

  expect(screen.getByText("orfs_finish_execution")).toBeTruthy();
  expect(screen.getByText("1 archived entries · 0 of them are layout bodies (GDS / DEF / ODB).")).toBeTruthy();
  expect(screen.getByText("Other 1")).toBeTruthy();
});

it("wires the viewer to the archived body and degrades honestly without WebGL", () => {
  renderView({ artifacts: [artifact()] });

  expect(screen.getByText("Layout viewer (DEF / GDS)")).toBeTruthy();
  expect(screen.getByText(/6_final\.gds \/ 6_final\.def \/ 6_final\.odb/)).toBeTruthy();
  // jsdom 没有 WebGL 实现：拿不到上下文就如实报不可用，不画假版图也不留空白当成功。
  expect(screen.getByText(/3D is unavailable/)).toBeTruthy();
  expect(screen.queryByText(/Layout view is not wired/)).toBeNull();
  expect(document.querySelector("svg")).toBeNull();
});

it("asks for a run before trying to read any layout body", () => {
  renderView({ artifacts: [artifact()], runId: "" });

  expect(screen.getByText("Select an ORFS run to read its layout body.")).toBeTruthy();
  expect(screen.queryByText(/3D is unavailable/)).toBeNull();
});

it("surfaces a report read failure instead of falling back to an empty list", () => {
  renderView({ artifacts: [], error: new Error("Invalid ORFS payload: artifact 6_final.gds is not an object") });

  const alert = screen.getByRole("alert");
  expect(alert.textContent).toContain("artifact 6_final.gds is not an object");
  expect(screen.queryByText("This run archived no artifacts, so there is nothing to view.")).toBeNull();
});
