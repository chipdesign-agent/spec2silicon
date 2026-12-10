import { describe, expect, it } from "vitest";

import { loginPageHref, safeReturnTo } from "./loginRoute";

describe("safeReturnTo", () => {
  it("keeps local paths, query strings and fragments", () => {
    expect(safeReturnTo("/runs/abc?tab=evidence#waveform")).toBe(
      "/runs/abc?tab=evidence#waveform",
    );
  });

  it.each([
    undefined,
    "",
    "runs/abc",
    "https://evil.example/workspace",
    "//evil.example/workspace",
    "/\\evil.example/workspace",
    "/workspaces\r\nLocation: https://evil.example",
    "/login?return_to=%2Fworkspaces",
  ])("falls back to Projects for unsafe value %j", (value) => {
    expect(safeReturnTo(value)).toBe("/projects");
  });

  it("normalizes dot segments without leaving the same origin", () => {
    expect(safeReturnTo("/runs/../workspaces?space=one")).toBe("/workspaces?space=one");
  });
});

describe("loginPageHref", () => {
  it("encodes the validated return path", () => {
    expect(loginPageHref("/runs/abc?tab=evidence")).toBe(
      "/login?return_to=%2Fruns%2Fabc%3Ftab%3Devidence",
    );
  });

  it("never emits an external return target", () => {
    expect(loginPageHref("https://evil.example")).toBe(
      "/login?return_to=%2Fprojects",
    );
  });
});
