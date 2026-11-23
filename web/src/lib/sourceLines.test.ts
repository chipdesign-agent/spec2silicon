import { describe, expect, it } from "vitest";

import {
  isLineVisible,
  numberedLines,
  parseLineParam,
  splitLines,
} from "./sourceLines";

describe("splitLines", () => {
  it("normalizes CRLF and lone CR", () => {
    expect(splitLines("a\r\nb\rc")).toEqual(["a", "b", "c"]);
  });

  it("drops only the final newline", () => {
    expect(splitLines("a\n")).toEqual(["a"]);
    expect(splitLines("a\n\n")).toEqual(["a", ""]);
  });

  it("returns no lines for empty input", () => {
    expect(splitLines("")).toEqual([]);
  });
});

describe("numberedLines", () => {
  it("uses 1-based line numbers", () => {
    expect(numberedLines("x\ny")).toEqual([
      { number: 1, text: "x" },
      { number: 2, text: "y" },
    ]);
  });
});

describe("parseLineParam", () => {
  it("accepts positive integers and clamps to the file length", () => {
    expect(parseLineParam("82", 100)).toBe(82);
    expect(parseLineParam("82", 40)).toBe(40);
    expect(parseLineParam(" 7 ", 10)).toBe(7);
  });

  it("rejects non-numeric input, zero and empty files", () => {
    expect(parseLineParam(null, 10)).toBeNull();
    expect(parseLineParam("abc", 10)).toBeNull();
    expect(parseLineParam("0", 10)).toBeNull();
    expect(parseLineParam("-3", 10)).toBeNull();
    expect(parseLineParam("5", 0)).toBeNull();
  });
});

describe("isLineVisible", () => {
  it("checks the 1..total range", () => {
    expect(isLineVisible(1, 3)).toBe(true);
    expect(isLineVisible(3, 3)).toBe(true);
    expect(isLineVisible(4, 3)).toBe(false);
    expect(isLineVisible(0, 3)).toBe(false);
    expect(isLineVisible(1, 0)).toBe(false);
  });
});
