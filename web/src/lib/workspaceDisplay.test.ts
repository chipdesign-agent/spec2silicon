/**
 * 空间展示规则：界面上出现的是名字，不是内部标识；但也不能出现空白标签。
 *
 * 第 3 条用例来自真实浏览器验收：一条 `project_admin` 的团队级授权没有挂具体
 * 工作区（`workspace: null`），面板里那一项的名字渲染成了空字符串——
 * 用户看到一排空白条目，比看到 ID 更糟。这里把回落链钉死。
 */
import { describe, expect, it } from "vitest";

import type { RoleV3, SpaceViewV3 } from "../api/enterprise";
import {
  findSpace,
  groupByProject,
  isSpaceAdmin,
  scopeOf,
  scopePath,
  spaceHref,
  spaceLabel,
} from "./workspaceDisplay";

function space(overrides: Partial<SpaceViewV3> = {}): SpaceViewV3 {
  return {
    tenant: "acme", tenant_name: "Acme",
    project: "chip", project_name: "Chip RTL",
    workspace: "main", workspace_name: "Main flow",
    owner: "user:alice", visibility: "shared", role: "developer" as RoleV3,
    ...overrides,
  };
}

describe("spaceLabel", () => {
  it("uses the display name an admin chose", () => {
    expect(spaceLabel(space())).toEqual({ primary: "Main flow", secondary: "Chip RTL", idFallback: false });
  });

  it("falls back to the workspace id and flags it as a fallback", () => {
    const label = spaceLabel(space({ workspace_name: null }));
    expect(label.primary).toBe("main");
    expect(label.idFallback).toBe(true);
  });

  it("labels a workspace-less project grant with the project instead of blank text", () => {
    const label = spaceLabel(space({ workspace: null, workspace_name: null, role: "project_admin" }));
    expect(label.primary).toBe("Chip RTL");
    expect(label.idFallback).toBe(true);
  });

  it("labels a tenant-only grant with the tenant name", () => {
    const label = spaceLabel(space({ project: null, project_name: null, workspace: null, workspace_name: null }));
    expect(label.primary).toBe("Acme");
  });

  it("treats a whitespace-only name as missing", () => {
    expect(spaceLabel(space({ workspace_name: "   " })).primary).toBe("main");
  });
});

describe("scope helpers", () => {
  it("refuses to build a href for a grant without a workspace", () => {
    const unbound = space({ workspace: null });
    expect(scopeOf(unbound)).toBeNull();
    expect(spaceHref(unbound)).toBeNull();
    expect(spaceHref(space())).toBe("/workspaces/acme/chip/main");
  });

  it("keeps the raw triple available for admin diagnostics only", () => {
    expect(scopePath(space())).toBe("acme/chip/main");
    expect(scopePath(space({ workspace: null }))).toBe("acme/chip");
    expect(isSpaceAdmin("project_admin")).toBe(true);
    expect(isSpaceAdmin("tenant_admin")).toBe(true);
    expect(isSpaceAdmin("developer")).toBe(false);
    expect(isSpaceAdmin("viewer")).toBe(false);
  });

  it("finds the space that matches the route scope exactly", () => {
    const spaces = [space(), space({ workspace: "other" })];
    expect(findSpace(spaces, { tenant: "acme", project: "chip", workspace: "other" })?.workspace).toBe("other");
    expect(findSpace(spaces, null)).toBeNull();
    expect(findSpace(spaces, { tenant: "acme", project: "chip", workspace: "gone" })).toBeNull();
  });

  it("groups spaces by project and skips grants with no project", () => {
    const groups = groupByProject([
      space(),
      space({ workspace: "other", workspace_name: "Other flow" }),
      space({ project: "boot", project_name: "Boot ROM", workspace: "lab", workspace_name: "Lab" }),
      space({ project: null, project_name: null }),
    ]);
    expect(groups.map((group) => group.title)).toEqual(["Chip RTL", "Boot ROM"]);
    expect(groups[0]?.spaces.map((item) => item.workspace)).toEqual(["main", "other"]);
    expect(groups[1]?.spaces.map((item) => item.workspace)).toEqual(["lab"]);
  });
});
