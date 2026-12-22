import { describe, expect, it } from "vitest";

import { tablistTarget } from "./tablist";

describe("tablistTarget", () => {
  it("cycles with ArrowLeft / ArrowRight", () => {
    expect(tablistTarget("ArrowRight", 0, 3)).toBe(1);
    expect(tablistTarget("ArrowRight", 2, 3)).toBe(0);
    expect(tablistTarget("ArrowLeft", 0, 3)).toBe(2);
    expect(tablistTarget("ArrowLeft", 2, 3)).toBe(1);
  });

  it("jumps to the ends with Home / End", () => {
    expect(tablistTarget("Home", 2, 3)).toBe(0);
    expect(tablistTarget("End", 0, 3)).toBe(2);
  });

  it("leaves other keys and empty lists alone", () => {
    expect(tablistTarget("Enter", 1, 3)).toBeNull();
    expect(tablistTarget("ArrowRight", 0, 0)).toBeNull();
  });
});
