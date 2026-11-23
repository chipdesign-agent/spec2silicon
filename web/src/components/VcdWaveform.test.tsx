/**
 * 波形交互：点击/键盘放游标、信号过滤、scope 分组、值表读数、信号选中与联动。
 * jsdom 没有布局，点击前必须给 canvas 一个固定矩形。
 */
import { useState } from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { SignalLinking } from "../lib/signalLines";
import { parseVcd, type VcdTrace } from "../lib/vcd";
import { VcdWaveform } from "./VcdWaveform";

const SAMPLE = [
  "$timescale 1ps $end",
  "$scope module top $end",
  "$var wire 1 ! clk $end",
  '$var wire 8 " din [7:0] $end',
  "$var wire 1 # empty $end",
  "$upscope $end",
  "$enddefinitions $end",
  "#0",
  "0!",
  'b00000000 "',
  "1#",
  "#10",
  "1!",
  "#20",
  "0!",
  'b10101010 "',
  "0#",
].join("\n");

/** 两个 scope 重复同名叶子信号（clk），用于验证分组不合并。 */
const DUAL = [
  "$timescale 1ps $end",
  "$scope module $rootio $end",
  "$var wire 1 ! clk $end",
  '$var wire 8 " din [7:0] $end',
  "$upscope $end",
  "$scope module fifo $end",
  "$var wire 1 # clk $end",
  "$var wire 1 $ full $end",
  "$upscope $end",
  "$enddefinitions $end",
  "#0",
  "0!",
  'b00000001 "',
  "1#",
  "1$",
].join("\n");

/** 与组件内部的 320px 最小宽度保持一致，点击换算才不会漂。 */
function stubRect(canvas: HTMLElement): void {
  vi.spyOn(canvas, "getBoundingClientRect").mockReturnValue({
    x: 0,
    y: 0,
    left: 0,
    top: 0,
    right: 320,
    bottom: 120,
    width: 320,
    height: 120,
    toJSON: () => ({}),
  } as DOMRect);
}

function waveformCanvas(): HTMLElement {
  return screen.getByRole("img", { name: "VCD waveform" });
}

/** 与页面一致：选中项由上层持有，这里用 state 模拟 URL 参数。 */
function Controlled({
  trace,
  onFindInRtl,
}: {
  trace: VcdTrace;
  onFindInRtl?: (name: string) => void;
}) {
  const [selected, setSelected] = useState<string | null>(null);
  return (
    <VcdWaveform trace={trace} linking={{ selected, onSelect: setSelected, onFindInRtl }} />
  );
}

function withLinking(trace: VcdTrace, linking: SignalLinking) {
  return render(<VcdWaveform trace={trace} linking={linking} />);
}

describe("VcdWaveform", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("places a cursor on click and shows every visible signal value", () => {
    render(<VcdWaveform trace={parseVcd(SAMPLE)} />);
    expect(screen.getByText(/Click the plot/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Clear cursor" })).toBeNull();

    const canvas = waveformCanvas();
    stubRect(canvas);
    fireEvent.click(canvas, { clientX: 250 });

    // 窗口 t=0..20，x=250 落在中间附近，吸附到最近的时间点 10。
    expect(screen.getByText("cursor t=10")).toBeTruthy();
    expect(screen.getByText("Values at t=10 1ps")).toBeTruthy();
    expect(screen.getByText("top.din[7:0]")).toBeTruthy();
    expect(screen.getByText("0x0")).toBeTruthy();
  });

  it("steps one time point with the arrow keys", () => {
    render(<VcdWaveform trace={parseVcd(SAMPLE)} />);
    const canvas = waveformCanvas();
    stubRect(canvas);
    fireEvent.click(canvas, { clientX: 190 });
    expect(screen.getByText("cursor t=0")).toBeTruthy();

    fireEvent.keyDown(canvas, { key: "ArrowRight" });
    expect(screen.getByText("cursor t=10")).toBeTruthy();

    fireEvent.keyDown(canvas, { key: "ArrowLeft" });
    expect(screen.getByText("cursor t=0")).toBeTruthy();
  });

  it("filters visible signals and their values", () => {
    render(<VcdWaveform trace={parseVcd(SAMPLE)} />);
    const canvas = waveformCanvas();
    stubRect(canvas);
    fireEvent.click(canvas, { clientX: 308 });
    expect(screen.getAllByText(/top\./)).toHaveLength(3);

    fireEvent.change(screen.getByLabelText("Filter signals"), { target: { value: "DIN" } });

    expect(screen.getByText(/1 of 3 signals/)).toBeTruthy();
    expect(screen.getAllByText(/top\./)).toHaveLength(1);
    expect(screen.getByText("0xAA")).toBeTruthy();
  });

  it("clears the cursor and hides the value table", () => {
    render(<VcdWaveform trace={parseVcd(SAMPLE)} />);
    const canvas = waveformCanvas();
    stubRect(canvas);
    fireEvent.click(canvas, { clientX: 250 });

    fireEvent.click(screen.getByRole("button", { name: "Clear cursor" }));

    expect(screen.queryByText(/Values at t=/)).toBeNull();
    expect(screen.getByText(/Click the plot/)).toBeTruthy();
  });

  it("filters by scope and keeps the value table in sync", () => {
    render(<VcdWaveform trace={parseVcd(DUAL)} />);
    const canvas = waveformCanvas();
    stubRect(canvas);
    fireEvent.click(canvas, { clientX: 250 });

    expect(screen.getAllByText(/fifo\./)).toHaveLength(2);
    expect(screen.getAllByText(/\$rootio\./)).toHaveLength(2);

    const rootio = screen.getByRole("button", { name: /\$rootio/ });
    fireEvent.click(rootio);

    expect(rootio.getAttribute("aria-pressed")).toBe("true");
    expect(screen.getByText(/2 of 4 signals/)).toBeTruthy();
    expect(screen.getAllByText(/\$rootio\./)).toHaveLength(2);
    expect(screen.queryByText(/fifo\./)).toBeNull();

    // 再点一次取消，回到全部信号。
    fireEvent.click(rootio);
    expect(screen.getByText(/4 of 4 signals/)).toBeTruthy();
  });

  it("selects a signal by clicking its label, and offers the RTL jump", () => {
    const onFindInRtl = vi.fn();
    render(<Controlled trace={parseVcd(SAMPLE)} onFindInRtl={onFindInRtl} />);
    const canvas = waveformCanvas();
    stubRect(canvas);

    // 标签区第 0 行（HEADER_H=24，行高 20+3），不移动游标。
    fireEvent.click(canvas, { clientX: 40, clientY: 30 });

    expect(screen.getByText("top.clk")).toBeTruthy();
    expect(screen.getByText(/Click the plot/)).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Find in RTL" }));
    expect(onFindInRtl).toHaveBeenCalledWith("top.clk");

    fireEvent.click(screen.getByRole("button", { name: "Clear selection" }));
    expect(screen.queryByText("top.clk")).toBeNull();
  });

  it("says when the selected signal is filtered out instead of highlighting nothing", () => {
    withLinking(parseVcd(SAMPLE), { selected: "top.empty", onSelect: vi.fn() });

    fireEvent.change(screen.getByLabelText("Filter signals"), { target: { value: "clk" } });

    expect(screen.getByText(/hidden by the current filter/)).toBeTruthy();
  });

  it("says when the dump does not declare the selected signal", () => {
    withLinking(parseVcd(SAMPLE), { selected: "fifo.missing", onSelect: vi.fn() });

    expect(screen.getByText(/does not declare the selected signal/)).toBeTruthy();
  });
});
