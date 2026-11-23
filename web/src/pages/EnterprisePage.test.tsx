/**
 * 企业页鉴权模式连线（阶段 2）：非 OIDC 模式常驻"开发模式"警示，且不显示 SSO 按钮。
 *
 * 纯逻辑（取值映射、警示文案）由 `hooks/useEnterpriseAuthMode.test.tsx` 覆盖；
 * 这里只验证页面是否真的把两者接线：health 决定横幅，OIDC 才给登录入口。
 */
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiProvider } from "../api/provider";
import { EnterprisePage } from "./EnterprisePage";

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: status === 200 ? "OK" : "Unauthorized",
    headers: new Headers({ "content-type": "application/json" }),
    json: async () => body,
    blob: async () => new Blob([]),
  } as unknown as Response;
}

/** health 返回给定模式；会话一律 401，页面停在"未登录"分支。 */
function stubApi(auth: string) {
  const calls: string[] = [];
  const mock = vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input);
    calls.push(url);
    if (url.includes("/api/v3/health")) {
      return jsonResponse({ version: "0.3.0", auth, oidc_configured: auth === "oidc" });
    }
    return jsonResponse({ code: "AUTHENTICATION_REQUIRED", message: "missing session" }, 401);
  });
  vi.stubGlobal("fetch", mock);
  return calls;
}

function renderPage() {
  return render(
    <ApiProvider>
      <MemoryRouter initialEntries={["/enterprise"]}>
        <EnterprisePage />
      </MemoryRouter>
    </ApiProvider>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("EnterprisePage auth modes", () => {
  it("shows a persistent development banner and no SSO button for local_token", async () => {
    stubApi("local_token");
    renderPage();

    expect(await screen.findByRole("note")).toBeTruthy();
    expect(screen.getByText(/Development mode/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Sign in with SSO" })).toBeNull();
    expect(screen.getByText(/SSO is not used in this mode/)).toBeTruthy();
  });

  it("warns that authentication is disabled in none mode", async () => {
    stubApi("none");
    renderPage();

    expect(await screen.findByRole("note")).toBeTruthy();
    expect(screen.getByText(/authentication is disabled/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Sign in with SSO" })).toBeNull();
  });

  it("keeps the SSO login path and shows no banner for oidc", async () => {
    stubApi("oidc");
    renderPage();

    expect(
      await screen.findByRole("button", { name: "Sign in with SSO" }),
    ).toBeTruthy();
    expect(screen.queryByRole("note")).toBeNull();
  });
});
