/**
 * ``CapabilityNotice`` 的错误语义（Phase 1.2 / Stage D）。
 *
 * 钉住的规则只有一条主线：**状态码不是能力声明**。
 * - 404 在 v3 里被刻意合并（不存在 / 当前身份无权得知其存在，反探测），它不能
 *   被翻译成"这项能力没部署"；
 * - 503 可能是工具不可用，也可能只是服务故障，只有明确的工具码才可以说工具缺失；
 * - 401 / 403 / 409 / 412 / 422 各自的语义必须留在原地；
 * - 501 与 ``CAPABILITY_NOT_AVAILABLE`` 是**前端预留**：后端目前既不产出 501，
 *   也不产出该 code（见 ``app/errors.py``，无任何 501），因此这两个分支只能由
 *   显式声明触发，绝不能由状态码推断。
 *
 * 每条分支都要求保留 ``code (status)`` 技术细节与 Retry 行为。
 */
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { ApiError } from "../api/shared";
import { CapabilityNotice } from "./CapabilityNotice";

const CAPABILITY = "Simulator profiles";

function show(error: unknown, onRetry?: () => void) {
  render(<CapabilityNotice error={error} onRetry={onRetry} capability={CAPABILITY} />);
}

function alertText() {
  return screen.getByRole("alert").textContent ?? "";
}

describe("CapabilityNotice", () => {
  it("renders nothing without an error", () => {
    show(null);
    expect(screen.queryByRole("alert")).toBeNull();
  });

  describe("404 一律按「拿不到资源」解释，不再冒充能力缺失", () => {
    it("RESOURCE_NOT_FOUND gets a neutral resource notice", () => {
      show(new ApiError(404, "RESOURCE_NOT_FOUND", "工作区不存在或不属于当前所有者", null));
      expect(screen.getByRole("heading", { name: `${CAPABILITY} is not available` })).toBeTruthy();
      expect(alertText()).toContain("RESOURCE_NOT_FOUND (404)");
      expect(alertText()).not.toContain("is not enabled");
      expect(alertText()).not.toContain("deployment");
    });

    it("a bare 404 without a known code is still not a capability claim", () => {
      show(new ApiError(404, "NOT_FOUND", "no such design", null));
      expect(screen.getByRole("heading", { name: `${CAPABILITY} is not available` })).toBeTruthy();
      expect(alertText()).toContain("NOT_FOUND (404)");
      expect(alertText()).not.toContain("is not enabled");
    });

    it("the neutral wording admits both readings instead of asserting one", () => {
      show(new ApiError(404, "RESOURCE_NOT_FOUND", "gone", null));
      expect(alertText()).toContain("may be absent, or hidden from you");
    });
  });

  describe("接口自身的失败与后端故障都不等于未部署", () => {
    it("HTTP_ERROR gets an interface-failure notice", () => {
      show(new ApiError(404, "HTTP_ERROR", "Not Found", null));
      expect(screen.getByRole("heading", { name: `${CAPABILITY} request failed` })).toBeTruthy();
      expect(alertText()).toContain("no machine-readable code");
      expect(alertText()).toContain("HTTP_ERROR (404)");
      expect(alertText()).not.toContain("is not enabled");
    });

    it("the HTTP_<status> fallback gets the same interface wording", () => {
      show(new ApiError(404, "HTTP_404", "404 Not Found", null));
      expect(screen.getByRole("heading", { name: `${CAPABILITY} request failed` })).toBeTruthy();
      expect(alertText()).toContain("HTTP_404 (404)");
    });

    it("an interface failure is worded differently from a missing resource", () => {
      const { unmount } = render(
        <CapabilityNotice error={new ApiError(404, "HTTP_503", "bad gateway", null)} capability={CAPABILITY} />,
      );
      expect(screen.getByRole("heading", { name: `${CAPABILITY} request failed` })).toBeTruthy();
      unmount();
      show(new ApiError(404, "RESOURCE_NOT_FOUND", "gone", null));
      expect(screen.getByRole("heading", { name: `${CAPABILITY} is not available` })).toBeTruthy();
    });

    it("a 503 without a tool code is a runtime fault, not a deployment statement", () => {
      show(new ApiError(503, "UNAVAILABLE", "backend exploded", null));
      expect(screen.getByRole("heading", { name: `${CAPABILITY} could not be loaded` })).toBeTruthy();
      expect(alertText()).toContain("not a statement about what is deployed");
      expect(alertText()).toContain("UNAVAILABLE (503)");
      expect(alertText()).not.toContain("is not enabled");
    });

    it("a 500 keeps the same runtime-fault wording", () => {
      show(new ApiError(500, "STORAGE_BACKEND_ERROR", "db down", null));
      expect(screen.getByRole("heading", { name: `${CAPABILITY} could not be loaded` })).toBeTruthy();
      expect(alertText()).toContain("STORAGE_BACKEND_ERROR (500)");
    });
  });

  describe("只有明确的工具码才可以说工具/许可不可用", () => {
    it.each([
      ["NOT_INSTALLED", "not installed in this deployment"],
      ["UNSUPPORTED", "not supported"],
      ["LICENSE_UNAVAILABLE", "license is not available"],
    ])("%s 说出自己的原因", async (code, reason) => {
      show(new ApiError(503, code, "tool problem", null));
      expect(screen.getByRole("heading", { name: `${CAPABILITY} is unavailable` })).toBeTruthy();
      expect(alertText()).toContain(reason);
      expect(alertText()).toContain(`${code} (503)`);
      // 单个工具缺失不得被夸大成整个能力未部署。
      expect(alertText()).not.toContain("is not enabled");
      expect(alertText()).not.toContain("does not expose");
    });

    it("accepts a tool code arriving with a 404 as well", () => {
      // 既有面板里确有 NOT_INSTALLED + 404 的组合；判据是 code，不是 status。
      show(new ApiError(404, "NOT_INSTALLED", "storage profile not enabled", null));
      expect(screen.getByRole("heading", { name: `${CAPABILITY} is unavailable` })).toBeTruthy();
      expect(alertText()).toContain("not installed in this deployment");
    });
  });

  describe("认证与授权语义保持原状", () => {
    it("403 stays a permission statement", () => {
      show(new ApiError(403, "ACCESS_DENIED", "nope", null));
      expect(screen.getByText("You do not have permission to read this resource.")).toBeTruthy();
      expect(screen.queryByRole("heading", { name: `${CAPABILITY} is not available` })).toBeNull();
    });

    it("401 stays an authentication statement", () => {
      show(new ApiError(401, "AUTHENTICATION_REQUIRED", "sign in", null));
      expect(alertText()).toContain("session is no longer valid");
      expect(screen.queryByRole("heading", { name: /is not (enabled|available)/ })).toBeNull();
    });
  });

  describe("业务错误仍由各自的 code 表达", () => {
    it.each([
      [409, "CONFLICT"],
      [412, "PRECONDITION_FAILED"],
      [422, "VALIDATION_ERROR"],
    ])("%s keeps only the technical detail", (status, code) => {
      show(new ApiError(status, code, "business", null));
      expect(screen.getByText(`${code} (${status})`)).toBeTruthy();
      expect(screen.queryByRole("heading")).toBeNull();
    });
  });

  describe("501 / CAPABILITY_NOT_AVAILABLE 是前端预留，且只能显式触发", () => {
    it("an explicit 501 is reported as not enabled", () => {
      show(new ApiError(501, "NOT_IMPLEMENTED", "nope", null));
      expect(screen.getByRole("heading", { name: `${CAPABILITY} is not enabled` })).toBeTruthy();
      expect(alertText()).toContain("explicitly reports");
      expect(alertText()).toContain("NOT_IMPLEMENTED (501)");
    });

    it("CAPABILITY_NOT_AVAILABLE is honoured regardless of status", () => {
      show(new ApiError(400, "CAPABILITY_NOT_AVAILABLE", "nope", null));
      expect(screen.getByRole("heading", { name: `${CAPABILITY} is not enabled` })).toBeTruthy();
    });

    it("nothing infers it from a status code alone", () => {
      // 后端当前既不产出 501 也不产出该 code：任何 4xx/5xx 都不得走到这条措辞上。
      for (const [status, code] of [[404, "RESOURCE_NOT_FOUND"], [503, "UNAVAILABLE"],
        [500, "TOOL_ERROR"], [403, "ACCESS_DENIED"]] as const) {
        const { unmount } = render(
          <CapabilityNotice error={new ApiError(status, code, "x", null)} capability={CAPABILITY} />,
        );
        expect(screen.queryByText(`${CAPABILITY} is not enabled`)).toBeNull();
        unmount();
      }
    });
  });

  describe("保留 Retry 与技术细节", () => {
    it("offers Retry on the panel branches and invokes the callback", () => {
      const onRetry = vi.fn();
      show(new ApiError(404, "RESOURCE_NOT_FOUND", "gone", null), onRetry);
      fireEvent.click(screen.getByRole("button", { name: "Retry" }));
      expect(onRetry).toHaveBeenCalledTimes(1);
    });

    it("offers Retry on the tool branch too", () => {
      const onRetry = vi.fn();
      show(new ApiError(503, "LICENSE_UNAVAILABLE", "no license", null), onRetry);
      fireEvent.click(screen.getByRole("button", { name: "Retry" }));
      expect(onRetry).toHaveBeenCalledTimes(1);
    });

    it("does not invent a Retry affordance where none existed before", () => {
      show(new ApiError(403, "ACCESS_DENIED", "nope", null));
      expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
    });

    it("keeps the code and status visible on every panel branch", () => {
      for (const error of [new ApiError(404, "RESOURCE_NOT_FOUND", "x", null),
        new ApiError(404, "HTTP_ERROR", "x", null),
        new ApiError(503, "NOT_INSTALLED", "x", null),
        new ApiError(503, "UNAVAILABLE", "x", null)]) {
        const { unmount } = render(
          <CapabilityNotice error={error} capability={CAPABILITY} />,
        );
        expect(screen.getByText(`${error.code} (${error.status})`)).toBeTruthy();
        unmount();
      }
    });
  });

  it("falls back to the plain message for non-API errors", () => {
    show(new Error("offline"));
    expect(screen.getByText("offline")).toBeTruthy();
    expect(screen.queryByRole("heading")).toBeNull();
  });
});
