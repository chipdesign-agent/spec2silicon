/**
 * 工作区路径与最近访问记忆：编码、路径解析、损坏数据的降级。
 * 这些值直接决定侧栏链接，解析错了会把人带到别的工作区，所以逐条钉住。
 */
import { beforeEach, describe, expect, it } from "vitest";

import {
  designCanvasHref,
  RECENT_DESIGN_KEY,
  RECENT_SPACE_KEY,
  readRecentDesign,
  readRecentWorkspace,
  rememberDesign,
  rememberWorkspace,
  scopeFromPath,
  workspaceHref,
} from "./workspaceLink";

const SPACE = { tenant: "acme", project: "chip", workspace: "main" };

describe("workspaceLink", () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  it("encodes every path segment", () => {
    expect(workspaceHref({ tenant: "a b", project: "c/d", workspace: "é" }))
      .toBe("/workspaces/a%20b/c%2Fd/%C3%A9");
    expect(designCanvasHref(SPACE, "d 1")).toBe("/workspaces/acme/chip/main/designs/d%201/canvas");
  });

  it("reads the scope from the workspace root and any nested route", () => {
    expect(scopeFromPath("/workspaces/acme/chip/main")).toEqual(SPACE);
    expect(scopeFromPath("/workspaces/acme/chip/main/designs/d-1/canvas")).toEqual(SPACE);
  });

  it("returns null for other routes or malformed encoding", () => {
    expect(scopeFromPath("/")).toBeNull();
    expect(scopeFromPath("/workspaces")).toBeNull();
    expect(scopeFromPath("/workspaces/acme")).toBeNull();
    expect(scopeFromPath("/workspaces/%E0%A4%A/x/y")).toBeNull();
  });

  it("round-trips the last workspace and survives corrupted storage", () => {
    expect(readRecentWorkspace()).toBeNull();
    rememberWorkspace(SPACE);
    expect(readRecentWorkspace()).toEqual(SPACE);

    window.localStorage.setItem(RECENT_SPACE_KEY, "{not json");
    expect(readRecentWorkspace()).toBeNull();

    window.localStorage.setItem(RECENT_SPACE_KEY, JSON.stringify({ tenant: "acme" }));
    expect(readRecentWorkspace()).toBeNull();
  });

  it("only returns a remembered design that belongs to the requested scope", () => {
    rememberDesign(SPACE, "d-1");
    expect(readRecentDesign(SPACE)).toEqual({ scope: SPACE, designId: "d-1" });
    expect(readRecentDesign({ tenant: "other", project: "chip", workspace: "main" })).toBeNull();
    expect(readRecentDesign(null)).toBeNull();

    window.localStorage.setItem(RECENT_DESIGN_KEY, JSON.stringify({ scope: SPACE, designId: "" }));
    expect(readRecentDesign(SPACE)).toBeNull();
  });
});
