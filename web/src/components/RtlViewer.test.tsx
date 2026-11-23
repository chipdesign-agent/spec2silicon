/** RTL 只读视图：行号、锚点夹紧、点击回写、错误、空文件、信号联动。 */
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { ApiClient } from "../api/client";
import type { ArtifactRef } from "../api/types";
import { RtlViewer } from "./RtlViewer";

const ARTIFACT = {
  run_id: "run-1",
  name: "fifo_v2_rtl",
  version: 2,
  filename: "rtl.sv",
  checksum: `sha256:${"a".repeat(64)}`,
  size_bytes: 120,
  media_type: "text/x-systemverilog",
  kind: "RTL",
  phase: null,
  created_at: "2026-11-21T00:00:00Z",
} as unknown as ArtifactRef;

const SOURCE = "module fifo;\n  wire empty;\nendmodule\n";

/** 带端口声明，用于验证"信号 → 声明行"的整词文本匹配。 */
const PORTS = [
  "module fifo (",
  "  input  logic clk,",
  "  output logic empty",
  ");",
  "  wire din_extra;",
  "endmodule",
].join("\n");

/** 声明 + 使用 + 注释：验证"全部出现处"高亮会跳过注释行。 */
const USES = [
  "module fifo (",
  "  input logic wr_en,",
  "  // wr_en is documented here",
  "  always_ff @(posedge clk) begin",
  "    if (wr_en) count <= count + 1;",
  "  end",
  "  assign full = (count == 16);",
  "endmodule",
].join("\n");

function fakeClient(outcome: Blob | Error): ApiClient {
  const fetchArtifact = vi.fn(() =>
    outcome instanceof Error
      ? Promise.reject(outcome)
      : Promise.resolve({
          blob: outcome,
          filename: "rtl.sv",
          checksum: null,
          version: null,
        }),
  );
  return { fetchArtifact } as unknown as ApiClient;
}

function renderViewer(options: {
  blob?: Blob | Error;
  line?: number | null;
  signal?: string | null;
  hasWaveform?: boolean;
} = {}) {
  const onSelectLine = vi.fn();
  const onShowWaveform = vi.fn();
  const onClearSignal = vi.fn();
  const client = fakeClient(options.blob ?? new Blob([SOURCE]));
  render(
    <RtlViewer
      client={client}
      runId="run-1"
      artifact={ARTIFACT}
      requestedLine={options.line ?? null}
      onSelectLine={onSelectLine}
      signal={options.signal ?? null}
      hasWaveform={options.hasWaveform ?? false}
      onShowWaveform={onShowWaveform}
      onClearSignal={onClearSignal}
    />,
  );
  return { onSelectLine, onShowWaveform, onClearSignal };
}

describe("RtlViewer", () => {
  it("numbers every line and marks the requested one", async () => {
    renderViewer({ line: 2 });

    expect(await screen.findByText("Line 2 of 3")).toBeTruthy();
    expect(screen.getAllByRole("button").map((node) => node.textContent)).toEqual([
      "1",
      "2",
      "3",
    ]);

    const target = screen.getByText("wire empty;").closest("li");
    expect(target?.getAttribute("aria-current")).toBe("true");
    expect(target?.className).toContain("is-target");
  });

  it("clamps a line number larger than the file", async () => {
    renderViewer({ line: 99 });

    expect(await screen.findByText("Line 3 of 3")).toBeTruthy();
  });

  it("reports a click on a line number", async () => {
    const { onSelectLine } = renderViewer();

    fireEvent.click(await screen.findByRole("button", { name: "2" }));

    expect(onSelectLine).toHaveBeenCalledWith(2);
  });

  it("shows the API error instead of an empty viewer", async () => {
    renderViewer({ blob: new Error("boom") });

    expect(await screen.findByText(/boom/)).toBeTruthy();
  });

  it("says so when the artifact is empty", async () => {
    renderViewer({ blob: new Blob([""]) });

    expect(await screen.findByText("The RTL artifact is empty.")).toBeTruthy();
  });

  it("turns a linked signal into candidate declaration lines and says it is a text match", async () => {
    const { onSelectLine } = renderViewer({ blob: new Blob([PORTS]), signal: "fifo.empty" });

    // 没有显式行号时，落到第一条文本匹配（第 3 行）。
    expect(await screen.findByText("Line 3 of 6")).toBeTruthy();
    expect(screen.getByText(/Text match, not elaboration/)).toBeTruthy();
    expect(screen.getByText(/never failure/)).toBeTruthy();

    const chip = screen.getByRole("button", { name: "L3 · output" });
    expect(chip.getAttribute("aria-pressed")).toBe("true");
    fireEvent.click(chip);
    expect(onSelectLine).toHaveBeenCalledWith(3);
  });

  it("keeps the explicit line anchor ahead of the signal match", async () => {
    renderViewer({ blob: new Blob([PORTS]), line: 2, signal: "fifo.empty" });

    expect(await screen.findByText("Line 2 of 6")).toBeTruthy();
  });

  it("reports that a linked signal does not appear in the source", async () => {
    renderViewer({ blob: new Blob([PORTS]), signal: "fifo.nothing" });

    expect(await screen.findByText(/No occurrence of/)).toBeTruthy();
  });

  it("highlights every code occurrence and skips comments", async () => {
    const { onSelectLine } = renderViewer({ blob: new Blob([USES]), signal: "fifo.wr_en" });

    expect(await screen.findByText(/2 code occurrences on 2 lines/)).toBeTruthy();
    expect(screen.getByText(/1 declaration line/)).toBeTruthy();
    expect(screen.getByText(/not a connectivity result/)).toBeTruthy();

    const marks = Array.from(document.querySelectorAll("mark.ident-hit"));
    expect(marks.map((mark) => mark.textContent)).toEqual(["wr_en", "wr_en"]);

    // 注释里的提及不算出现，也不该被高亮。
    const comment = screen.getByText(/wr_en is documented/).closest("li");
    expect(comment?.querySelector("mark")).toBeNull();

    const next = screen.getByRole("button", { name: "Next occurrence" });
    expect(screen.getByRole("button", { name: "Previous occurrence" })).toHaveProperty(
      "disabled",
      true,
    );
    fireEvent.click(next);
    expect(onSelectLine).toHaveBeenCalledWith(5);
  });

  it("says zero declaration lines when the identifier is only used", async () => {
    const source = ["module m;", "  assign x = din;", "endmodule"].join("\n");
    renderViewer({ blob: new Blob([source]), signal: "din" });

    expect(await screen.findByText(/1 code occurrence on 1 line/)).toBeTruthy();
    expect(screen.getByText(/0 declaration lines/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /^L/ })).toBeNull();
  });

  it("offers the waveform round trip only when the run has a waveform", async () => {
    renderViewer({ blob: new Blob([PORTS]), signal: "fifo.empty" });

    expect(await screen.findByText(/Text match, not elaboration/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Show in waveform" })).toBeNull();
  });

  it("reports the linked signal when the user asks for the waveform", async () => {
    const { onShowWaveform } = renderViewer({
      blob: new Blob([PORTS]),
      signal: "fifo.empty",
      hasWaveform: true,
    });

    fireEvent.click(await screen.findByRole("button", { name: "Show in waveform" }));

    expect(onShowWaveform).toHaveBeenCalledWith("fifo.empty");
  });
});
