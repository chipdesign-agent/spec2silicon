/**
 * Canvas 作用域解析：只认会话授权的 workspace，URL 参数不能越权。
 *
 * 覆盖：scope 参数格式校验、租户/项目级授权被过滤、URL 未命中退回首个授权空间、
 * legacy 映射必须精确匹配 run id（前缀不算）。
 */
import { describe, expect, it } from "vitest";

import type { LegacyMappingListV3, SpaceRefV3, SpaceViewV3 } from "../api/enterprise";
import {
  chooseSpace,
  isRunMapped,
  parseSpaceParam,
  spaceKey,
  workspaceSpaces,
} from "./canvasScope";

const ACME_FLOW: SpaceRefV3 = { tenant: "acme", project: "widget", workspace: "flow" };
const ACME_RTL: SpaceRefV3 = { tenant: "acme", project: "widget", workspace: "rtl" };

function spaceView(overrides: Partial<SpaceViewV3> = {}): SpaceViewV3 {
  return {
    tenant: "acme",
    tenant_name: "Acme",
    project: "widget",
    project_name: "Widget",
    workspace: "flow",
    workspace_name: "Flow",
    owner: "user:alice",
    visibility: "shared",
    role: "developer",
    ...overrides,
  };
}

function mappings(ids: readonly string[]): LegacyMappingListV3 {
  return {
    items: ids.map((legacyRunId) => ({
      legacy_run_id: legacyRunId,
      tenant: "acme",
      project: "widget",
      workspace: "flow",
      owner: "user:alice",
      mapped_by: "user:alice",
      note: "",
      mapped_at: "2026-01-01T00:00:00Z",
    })),
    total: ids.length,
  };
}

describe("spaceKey", () => {
  it("joins the three scope segments", () => {
    expect(spaceKey(ACME_FLOW)).toBe("acme/widget/flow");
  });
});

describe("parseSpaceParam", () => {
  it("accepts exactly three safe segments", () => {
    expect(parseSpaceParam("acme/widget/flow")).toEqual(ACME_FLOW);
    expect(parseSpaceParam(" acme/widget/flow ")).toEqual(ACME_FLOW);
    expect(parseSpaceParam("a-1/b_2/c.3")).toEqual({
      tenant: "a-1",
      project: "b_2",
      workspace: "c.3",
    });
  });

  it("rejects missing, extra, empty or unsafe segments", () => {
    expect(parseSpaceParam(null)).toBeNull();
    expect(parseSpaceParam("")).toBeNull();
    expect(parseSpaceParam("acme/widget")).toBeNull();
    expect(parseSpaceParam("acme/widget/flow/extra")).toBeNull();
    expect(parseSpaceParam("acme//flow")).toBeNull();
    expect(parseSpaceParam("-acme/widget/flow")).toBeNull();
    expect(parseSpaceParam("acme/widget/flow;drop")).toBeNull();
    expect(parseSpaceParam("acme/widget/" + "x".repeat(65))).toBeNull();
  });
});

describe("workspaceSpaces", () => {
  it("drops tenant- and project-level grants and de-duplicates by key", () => {
    const spaces = workspaceSpaces([
      spaceView(),
      spaceView({ tenant_name: "duplicate" }),
      spaceView({ workspace: "rtl", workspace_name: "RTL" }),
      spaceView({ project: null, project_name: null, workspace: null, role: "tenant_admin" }),
      spaceView({ workspace: null, role: "project_admin" }),
    ]);

    expect(spaces.map(spaceKey)).toEqual(["acme/widget/flow", "acme/widget/rtl"]);
  });

  it("returns an empty list when the session has no workspace grant", () => {
    expect(workspaceSpaces([])).toEqual([]);
    expect(workspaceSpaces([spaceView({ workspace: null })])).toEqual([]);
  });
});

describe("chooseSpace", () => {
  it("uses the URL hint only when it matches a granted workspace", () => {
    expect(chooseSpace([ACME_FLOW, ACME_RTL], "acme/widget/rtl")).toEqual(ACME_RTL);
    expect(chooseSpace([ACME_FLOW], "evil/widget/flow")).toEqual(ACME_FLOW);
    expect(chooseSpace([ACME_FLOW], "acme/widget/rtl")).toEqual(ACME_FLOW);
  });

  it("falls back to the first grant and yields null without grants", () => {
    expect(chooseSpace([ACME_FLOW, ACME_RTL], null)).toEqual(ACME_FLOW);
    expect(chooseSpace([ACME_FLOW], "acme")).toEqual(ACME_FLOW);
    expect(chooseSpace([], "acme/widget/flow")).toBeNull();
    expect(chooseSpace([], null)).toBeNull();
  });
});

describe("isRunMapped", () => {
  it("requires an exact legacy run id match", () => {
    expect(isRunMapped(mappings(["run-1", "run-2"]), "run-2")).toBe(true);
    expect(isRunMapped(mappings(["run-1"]), "run-2")).toBe(false);
    expect(isRunMapped(mappings(["run-10"]), "run-1")).toBe(false);
  });

  it("treats an unresolved list as not mapped", () => {
    expect(isRunMapped(null, "run-1")).toBe(false);
    expect(isRunMapped(mappings([]), "run-1")).toBe(false);
  });
});
