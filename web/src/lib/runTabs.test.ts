import { describe, expect, it } from "vitest";

import {
  MAX_SIGNAL_PARAM,
  RUN_TABS,
  parseRunTab,
  parseSignalParam,
  withLine,
  withSignal,
  withTab,
} from "./runTabs";

describe("RUN_TABS", () => {
  it("names the read-only run tab Run viewer so it is not mistaken for the editable Canvas", () => {
    expect(RUN_TABS.find((tab) => tab.key === "canvas")?.label).toBe("Run viewer");
  });
});

describe("parseRunTab", () => {
  it("accepts known tabs and falls back to overview", () => {
    expect(parseRunTab("rtl")).toBe("rtl");
    expect(parseRunTab("canvas")).toBe("canvas");
    expect(parseRunTab("evidence")).toBe("evidence");
    expect(parseRunTab("nope")).toBe("overview");
    expect(parseRunTab(null)).toBe("overview");
  });
});

describe("withTab", () => {
  it("drops the tab param for overview and keeps unrelated params", () => {
    const next = withTab(new URLSearchParams("tab=rtl&line=82&limit=100"), "overview");
    expect(next.get("tab")).toBeNull();
    expect(next.get("line")).toBe("82");
    expect(next.get("limit")).toBe("100");
  });

  it("keeps the line anchor while staying on rtl", () => {
    const next = withTab(new URLSearchParams("tab=rtl&line=82"), "rtl");
    expect(next.get("tab")).toBe("rtl");
    expect(next.get("line")).toBe("82");
  });

  it("keeps the line anchor when leaving rtl so the round trip still lands", () => {
    const next = withTab(new URLSearchParams("tab=rtl&line=82"), "evidence");
    expect(next.get("tab")).toBe("evidence");
    expect(next.get("line")).toBe("82");
  });
});

describe("withLine", () => {
  it("sets and clears the anchor without touching the tab", () => {
    const set = withLine(new URLSearchParams("tab=rtl"), 82);
    expect(set.get("line")).toBe("82");
    expect(set.get("tab")).toBe("rtl");
    expect(withLine(set, null).get("line")).toBeNull();
  });
});

describe("parseSignalParam", () => {
  it("accepts hierarchical and indexed VCD names", () => {
    expect(parseSignalParam("fifo.wr_en")).toBe("fifo.wr_en");
    expect(parseSignalParam(" fifo.mem[3] ")).toBe("fifo.mem[3]");
    expect(parseSignalParam("$rootio.clk")).toBe("$rootio.clk");
  });

  it("rejects empty, over-long and non-name payloads", () => {
    expect(parseSignalParam(null)).toBeNull();
    expect(parseSignalParam("   ")).toBeNull();
    expect(parseSignalParam("a".repeat(MAX_SIGNAL_PARAM + 1))).toBeNull();
    expect(parseSignalParam("fifo.wr_en'; drop table")).toBeNull();
    expect(parseSignalParam("fifo/wr_en<script>")).toBeNull();
  });
});

describe("withSignal", () => {
  it("sets and clears the signal without touching tab or line", () => {
    const set = withSignal(new URLSearchParams("tab=evidence&line=82"), "fifo.wr_en");
    expect(set.get("signal")).toBe("fifo.wr_en");
    expect(set.get("tab")).toBe("evidence");
    expect(set.get("line")).toBe("82");

    const cleared = withSignal(set, null);
    expect(cleared.get("signal")).toBeNull();
    expect(cleared.get("line")).toBe("82");
  });

  it("trims the name and drops a blank selection", () => {
    expect(withSignal(new URLSearchParams(), " fifo.dout ").get("signal")).toBe("fifo.dout");
    expect(withSignal(new URLSearchParams("signal=fifo.dout"), "  ").get("signal")).toBeNull();
  });
});
