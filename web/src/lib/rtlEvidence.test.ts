import { expect, it } from "vitest";
import type { WaveformSignalView } from "../api/workspace";
import { matchingWaveforms } from "./rtlEvidence";

it("matches the design top, exact instance hierarchy and actual waveform width", () => {
  const signal = (path: string, width: number, symbol = "A"): WaveformSignalView => ({
    path, width, symbol, name: "result", kind: "wire", array_range: null, initial: null, changes: 0,
  });
  const first = signal("TOP.top.lane0.result", 2);
  const second = signal("other.top.lane0.result", 2, "B");
  expect(matchingWaveforms([first, second, signal("tb.dut.lane0.result", 2), signal("TOP.top.lane1.result", 2),
    signal("top.lane0.result", 8)], "top", { scope: ["lane0"], name: "result", width: 2 })).toEqual([first, second]);
});
