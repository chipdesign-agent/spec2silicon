/** 格式化函数的边界：只影响展示，不参与任何结论判定。 */
import { describe, expect, it } from "vitest";

import {
  elapsedSeconds,
  formatBytes,
  formatDurationSeconds,
  formatPercent,
  formatTimestamp,
  shortChecksum,
} from "./format";

describe("formatDurationSeconds", () => {
  it("renders seconds below one minute", () => {
    expect(formatDurationSeconds(0)).toBe("0s");
    expect(formatDurationSeconds(59.9)).toBe("59s");
  });

  it("renders minutes with a zero-padded remainder", () => {
    expect(formatDurationSeconds(60)).toBe("1m 00s");
    expect(formatDurationSeconds(80)).toBe("1m 20s");
    expect(formatDurationSeconds(3599)).toBe("59m 59s");
  });

  it("renders hours above an hour", () => {
    expect(formatDurationSeconds(3600)).toBe("1h 00m");
    expect(formatDurationSeconds(3900)).toBe("1h 05m");
  });

  it("never renders a negative or NaN duration", () => {
    expect(formatDurationSeconds(-5)).toBe("0s");
    expect(formatDurationSeconds(Number.NaN)).toBe("0s");
  });
});

describe("formatBytes", () => {
  it("keeps small sizes in bytes", () => {
    expect(formatBytes(0)).toBe("0 B");
    expect(formatBytes(1023)).toBe("1023 B");
  });

  it("switches to binary units at 1024", () => {
    expect(formatBytes(1024)).toBe("1.0 KiB");
    expect(formatBytes(1536)).toBe("1.5 KiB");
    expect(formatBytes(1024 * 1024)).toBe("1.0 MiB");
    expect(formatBytes(1024 * 1024 * 1024)).toBe("1.0 GiB");
  });

  it("reports invalid sizes instead of guessing", () => {
    expect(formatBytes(-1)).toBe("n/a");
    expect(formatBytes(Number.NaN)).toBe("n/a");
  });
});

describe("elapsedSeconds", () => {
  it("returns null when the start time is missing", () => {
    expect(elapsedSeconds(null, "2026-01-01T00:00:10Z")).toBeNull();
    expect(elapsedSeconds("not-a-date", null)).toBeNull();
  });

  it("measures between start and end", () => {
    expect(elapsedSeconds("2026-01-01T00:00:00Z", "2026-01-01T00:01:20Z")).toBe(80);
  });

  it("falls back to now while the run is still going", () => {
    const now = Date.parse("2026-01-01T00:00:30Z");
    expect(elapsedSeconds("2026-01-01T00:00:00Z", null, now)).toBe(30);
  });
});

describe("formatPercent and shortChecksum", () => {
  it("shows n/a instead of 0% when a metric is undefined", () => {
    expect(formatPercent(null)).toBe("n/a");
    expect(formatPercent(0)).toBe("0.0%");
    expect(formatPercent(42.56)).toBe("42.6%");
  });

  it("strips the sha256 prefix for display only", () => {
    expect(shortChecksum(null)).toBe("—");
    expect(shortChecksum("sha256:0123456789abcdef")).toBe("0123456789ab");
    expect(shortChecksum("abcdef")).toBe("abcdef");
  });
});

describe("formatTimestamp", () => {
  it("shows a dash for missing timestamps and echoes unparsable ones", () => {
    expect(formatTimestamp(null)).toBe("—");
    expect(formatTimestamp("not-a-date")).toBe("not-a-date");
  });
});
