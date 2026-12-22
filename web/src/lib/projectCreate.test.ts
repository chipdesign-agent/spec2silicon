/** 项目创建规则层：与后端标识规则保持一致，且只摊服务端确实返回的原因。 */
import { describe, expect, it } from "vitest";

import { ApiError } from "../api/shared";
import {
  SCOPE_ID_PATTERN,
  isValidScopeId,
  primaryWorkspace,
  projectWorkspaceId,
  scopeIdIssue,
  validationIssues,
} from "./projectCreate";

const space = (project: string | null, workspace: string | null) => ({ project, workspace });

describe("scope id rules", () => {
  it.each(["a", "local", "next-chip", "fifo_v2", "9lives", "a".repeat(24)])(
    "accepts %s", (value) => {
      expect(isValidScopeId(value)).toBe(true);
      expect(scopeIdIssue("project", value)).toBe("");
    },
  );

  it.each([
    ["Demo Proj", "pattern"],
    ["DemoProj", "pattern"],
    ["-lead", "pattern"],
    ["_lead", "pattern"],
    ["中文", "pattern"],
    ["a".repeat(25), "tooLong"],
    ["", "empty"],
    ["   ", "empty"],
  ])("rejects %s as %s", (value, issue) => {
    expect(scopeIdIssue("project", value)).toBe(`project.${issue}`);
  });

  it("matches the backend pattern exactly", () => {
    // app/security/scope.py: ^[a-z0-9][a-z0-9_-]{0,23}$
    expect(SCOPE_ID_PATTERN.source).toBe("^[a-z0-9][a-z0-9_-]{0,23}$");
  });
});

describe("validationIssues", () => {
  it("flattens the field reason and strips the pydantic prefix", () => {
    const error = new ApiError(422, "INVALID_REQUEST", "请求校验失败", {
      errors: [
        { loc: ["body", "project"], msg: "Value error, 必须是 1..24 位", type: "value_error" },
        { loc: ["body", "display_name"], msg: "Value error, display_name 不能超过 200 字符", type: "value_error" },
      ],
    });
    expect(validationIssues(error)).toEqual([
      { field: "project", message: "必须是 1..24 位" },
      { field: "display_name", message: "display_name 不能超过 200 字符" },
    ]);
  });

  it.each([
    ["non-422", new ApiError(404, "RESOURCE_NOT_FOUND", "作用域不存在或不可见", { level: "tenant" })],
    ["plain error", new Error("boom")],
    ["missing errors", new ApiError(422, "INVALID_REQUEST", "x", null)],
  ])("returns nothing for %s so the caller falls back to the generic message", (_name, cause) => {
    expect(validationIssues(cause)).toEqual([]);
  });
});

describe("one project = one workspace", () => {
  it("derives the workspace key from the project", () => {
    expect(projectWorkspaceId(" next-chip ")).toBe("next-chip");
  });

  it("prefers the same-key workspace over legacy extras", () => {
    const spaces = [space("chip", "dev"), space("chip", "chip"), space("chip", "local")];
    expect(primaryWorkspace(spaces, "chip")).toEqual(space("chip", "chip"));
  });

  it("falls back to the first accessible workspace for legacy projects", () => {
    const spaces = [space("chip", "dev"), space("chip", "local")];
    expect(primaryWorkspace(spaces, "chip")).toEqual(space("chip", "dev"));
  });

  it("ignores other projects and grants without a workspace", () => {
    const spaces = [space("other", "other"), space("chip", null)];
    expect(primaryWorkspace(spaces, "chip")).toBeNull();
  });
});
