import { describe, expect, it } from "vitest";

import {
  MAX_VCD_SIGNALS,
  bitsAt,
  busLabel,
  filterByScope,
  filterSignals,
  nearestTimeIndex,
  parseVcd,
  scopeGroups,
  scopeOf,
  sliceWindow,
  stepTime,
  timeAtX,
  valuesAt,
} from "./vcd";

const SAMPLE = [
  "$date today $end",
  "$version test $end",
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
  "$dumpvars",
  "$end",
].join("\n");

describe("parseVcd", () => {
  it("reads timescale, signal names and widths", () => {
    const trace = parseVcd(SAMPLE);
    expect(trace.timescale).toBe("1ps");
    expect(trace.signals.map((signal) => signal.name)).toEqual([
      "top.clk",
      "top.din[7:0]",
      "top.empty",
    ]);
    expect(trace.signals.map((signal) => signal.width)).toEqual([1, 8, 1]);
    expect(trace.signals[1]?.isBus).toBe(true);
    expect(trace.totalSignals).toBe(3);
    expect(trace.signalsTruncated).toBe(false);
  });

  it("records transitions per signal and the time axis", () => {
    const trace = parseVcd(SAMPLE);
    expect(trace.timeAxis).toEqual([0, 10, 20]);
    expect(trace.endTime).toBe(20);
    expect(trace.transitions.get("!")).toEqual([
      { t: 0, bits: "0" },
      { t: 10, bits: "1" },
      { t: 20, bits: "0" },
    ]);
    expect(trace.transitions.get('"')).toEqual([
      { t: 0, bits: "00000000" },
      { t: 20, bits: "10101010" },
    ]);
  });

  it("nests scopes and keeps x/z values verbatim", () => {
    const text = [
      "$scope module top $end",
      "$scope module dut $end",
      "$var wire 4 ! data $end",
      "$upscope $end",
      "$upscope $end",
      "$enddefinitions $end",
      "#0",
      "bxz01 !",
    ].join("\n");
    const trace = parseVcd(text);
    expect(trace.signals[0]?.name).toBe("top.dut.data");
    expect(trace.transitions.get("!")).toEqual([{ t: 0, bits: "xz01" }]);
  });

  it("truncates the signal list at the configured limit", () => {
    const declarations = Array.from(
      { length: 6 },
      (_, index) => `$var wire 1 ${String.fromCharCode(33 + index)} s${index} $end`,
    );
    const trace = parseVcd(
      ["$timescale 1ns $end", ...declarations, "$enddefinitions $end", "#0", "0!"].join("\n"),
      { maxSignals: 3 },
    );
    expect(trace.signals).toHaveLength(3);
    expect(trace.totalSignals).toBe(6);
    expect(trace.signalsTruncated).toBe(true);
  });

  it("stops recording once the change budget is exhausted", () => {
    const lines = ["$var wire 1 ! clk $end", "$enddefinitions $end"];
    for (let index = 0; index < 10; index += 1) {
      lines.push(`#${index}`, index % 2 === 0 ? "0!" : "1!");
    }
    const trace = parseVcd(lines.join("\n"), { maxChanges: 3 });
    expect(trace.transitionsTruncated).toBe(true);
    expect(trace.transitions.get("!")).toHaveLength(3);
  });

  it("returns an empty trace for malformed or header-only input", () => {
    const trace = parseVcd("");
    expect(trace.signals).toHaveLength(0);
    expect(trace.timeAxis).toHaveLength(0);
    expect(trace.endTime).toBe(0);

    const headerOnly = parseVcd("$timescale 1ns $end\n$enddefinitions $end");
    expect(headerOnly.signals).toHaveLength(0);
    expect(headerOnly.timescale).toBe("1ns");
  });

  it("exposes the production signal limit", () => {
    expect(MAX_VCD_SIGNALS).toBe(48);
  });
});

describe("bitsAt", () => {
  const list = [
    { t: 0, bits: "0" },
    { t: 10, bits: "1" },
    { t: 20, bits: "0" },
  ];

  it("returns the last value at or before the given time", () => {
    expect(bitsAt(list, -1)).toBe("");
    expect(bitsAt(list, 0)).toBe("0");
    expect(bitsAt(list, 9)).toBe("0");
    expect(bitsAt(list, 10)).toBe("1");
    expect(bitsAt(list, 99)).toBe("0");
  });
});

describe("busLabel", () => {
  it("renders binary strings as hex", () => {
    expect(busLabel("10101010")).toBe("0xAA");
    expect(busLabel("0000")).toBe("0x0");
  });

  it("keeps unknown and high-impedance bits verbatim", () => {
    expect(busLabel("xx")).toBe("xx");
    expect(busLabel("z")).toBe("z");
    expect(busLabel("")).toBe("?");
  });
});

describe("sliceWindow", () => {
  const trace = parseVcd(SAMPLE);

  it("returns a fixed-width window of time points", () => {
    const win = sliceWindow(trace, 0, 2);
    expect(win.times).toEqual([0, 10]);
    expect(win.t0).toBe(0);
    expect(win.t1).toBe(10);
  });

  it("clamps the start index and never produces a zero-width span", () => {
    const win = sliceWindow(trace, 99, 1);
    expect(win.startIdx).toBe(2);
    expect(win.times).toEqual([20]);
    expect(win.t1).toBeGreaterThan(win.t0);
  });

  it("handles an empty time axis", () => {
    const win = sliceWindow(parseVcd(""), 0, 100);
    expect(win.times).toHaveLength(0);
    expect(win.t1).toBeGreaterThan(win.t0);
  });
});

describe("nearestTimeIndex", () => {
  const axis = [0, 10, 20, 30];

  it("picks the closest point and prefers the left one on a tie", () => {
    expect(nearestTimeIndex(axis, 0)).toBe(0);
    expect(nearestTimeIndex(axis, 4)).toBe(0);
    expect(nearestTimeIndex(axis, 6)).toBe(1);
    expect(nearestTimeIndex(axis, 15)).toBe(1);
    expect(nearestTimeIndex(axis, 99)).toBe(3);
  });

  it("returns -1 for an empty axis", () => {
    expect(nearestTimeIndex([], 5)).toBe(-1);
  });
});

describe("timeAtX", () => {
  it("maps the plot area linearly and clamps outside it", () => {
    expect(timeAtX(190, 190, 100, 0, 100)).toBe(0);
    expect(timeAtX(240, 190, 100, 0, 100)).toBe(50);
    expect(timeAtX(9999, 190, 100, 0, 100)).toBe(100);
    expect(timeAtX(0, 190, 100, 10, 20)).toBe(10);
  });

  it("falls back to the window start when the plot has no width", () => {
    expect(timeAtX(5, 190, 0, 7, 9)).toBe(7);
  });
});

describe("valuesAt", () => {
  const trace = parseVcd(SAMPLE);

  it("reads every signal at one time point", () => {
    expect(valuesAt(trace, 15).map((value) => value.label)).toEqual(["1", "0x0", "1"]);
    expect(valuesAt(trace, 20).map((value) => value.label)).toEqual(["0", "0xAA", "0"]);
  });

  it("returns ? before the first change and keeps x/z bits verbatim", () => {
    expect(valuesAt(trace, -1).map((value) => value.label)).toEqual(["?", "?", "?"]);

    const unknown = parseVcd(
      ["$var wire 4 ! data $end", "$enddefinitions $end", "#0", "bxz01 !"].join("\n"),
    );
    expect(valuesAt(unknown, 0)[0]?.label).toBe("xz01");
  });

  it("can be limited to a filtered signal list", () => {
    const onlyBus = valuesAt(trace, 20, filterSignals(trace.signals, "din"));
    expect(onlyBus).toHaveLength(1);
    expect(onlyBus[0]?.name).toBe("top.din[7:0]");
    expect(onlyBus[0]?.label).toBe("0xAA");
  });
});

describe("filterSignals", () => {
  const trace = parseVcd(SAMPLE);

  it("matches names case-insensitively", () => {
    expect(filterSignals(trace.signals, "DIN").map((signal) => signal.name)).toEqual([
      "top.din[7:0]",
    ]);
    expect(filterSignals(trace.signals, "nope")).toHaveLength(0);
  });

  it("returns everything for a blank query", () => {
    expect(filterSignals(trace.signals, "   ")).toHaveLength(3);
  });
});

describe("stepTime", () => {
  it("walks the time axis and stops at both ends", () => {
    expect(stepTime([0, 10, 20], 0, 1)).toBe(10);
    expect(stepTime([0, 10, 20], 20, 1)).toBeNull();
    expect(stepTime([0, 10, 20], 0, -1)).toBeNull();
    expect(stepTime([0, 10, 20], 12, -1)).toBe(0);
    expect(stepTime([0, 10, 20], 12, 1)).toBe(20);
  });

  it("returns null for an empty axis", () => {
    expect(stepTime([], 0, 1)).toBeNull();
  });
});

describe("scopeOf", () => {
  it("takes the innermost prefix and leaves top-level names empty", () => {
    expect(scopeOf("fifo.wr_ptr")).toBe("fifo");
    expect(scopeOf("top.dut.data")).toBe("top.dut");
    expect(scopeOf("clk")).toBe("");
  });
});

describe("scopeGroups", () => {
  it("keeps first-seen order and counts each scope", () => {
    const trace = parseVcd(SAMPLE);
    expect(scopeGroups(trace.signals)).toEqual([{ scope: "top", count: 3 }]);
  });

  it("keeps scopes that repeat the same leaf name apart", () => {
    const trace = parseVcd(
      [
        "$timescale 1ps $end",
        "$scope module $rootio $end",
        "$var wire 1 ! clk $end",
        "$var wire 8 \" din [7:0] $end",
        "$upscope $end",
        "$scope module fifo $end",
        "$var wire 1 # clk $end",
        "$var wire 1 $ full $end",
        "$upscope $end",
        "$enddefinitions $end",
        "#0",
        "0!",
      ].join("\n"),
    );
    expect(trace.signals.map((signal) => signal.name)).toEqual([
      "$rootio.clk",
      "$rootio.din[7:0]",
      "fifo.clk",
      "fifo.full",
    ]);
    expect(scopeGroups(trace.signals)).toEqual([
      { scope: "$rootio", count: 2 },
      { scope: "fifo", count: 2 },
    ]);
  });

  it("returns an empty list for no signals", () => {
    expect(scopeGroups([])).toEqual([]);
  });
});

describe("filterByScope", () => {
  const trace = parseVcd(SAMPLE);

  it("returns every signal for null and only the matching scope otherwise", () => {
    expect(filterByScope(trace.signals, null)).toHaveLength(3);
    expect(filterByScope(trace.signals, "top")).toHaveLength(3);
    expect(filterByScope(trace.signals, "missing")).toHaveLength(0);
  });

  it("does not mutate the input list", () => {
    const all = filterByScope(trace.signals, null);
    all.pop();
    expect(trace.signals).toHaveLength(3);
  });
});
