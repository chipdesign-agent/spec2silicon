/**
 * 顶栏：两行布局 + 左上角第一个控件必须是工作台入口。
 *
 * 这条来自用户直接提出的两轮交互返工：
 * - 第一轮：`workspace-switcher <select>` 把「当前在哪个空间」伪装成可切换控件，
 *   实际切换要走 Projects 页 → 断言仍然没有 select、没有那个旧类名；
 * - 第二轮：只读的 `project / workspace` 芯片既没用又泄露内部路径，用户要求
 *   工作区选择单独占一行，鼠标移上来滑出面板 → 断言两行结构与第一行干净。
 */
import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";

import type { EnterpriseClient, RoleV3, SpaceViewV3 } from "../api/enterprise";
import type { EnterpriseSessionState } from "../hooks/useEnterpriseSession";
import { I18nProvider } from "../i18n/I18nContext";
import { ProductSessionContext } from "./ProductSessionContext";
import { AccountMenu, TopBar } from "./TopBar";

const SCOPE = { tenant: "acme", project: "chip", workspace: "main" };

function space(overrides: Partial<SpaceViewV3> = {}): SpaceViewV3 {
  return {
    tenant: "acme", tenant_name: "Acme",
    project: "chip", project_name: "Chip RTL",
    workspace: "main", workspace_name: "Main flow",
    owner: "user:alice", visibility: "shared", role: "developer" as RoleV3,
    ...overrides,
  };
}

function state(overrides: Partial<EnterpriseSessionState> = {}): EnterpriseSessionState {
  return {
    data: null, error: null, loading: false, refresh: vi.fn(), needsLogin: false,
    spaces: [], login: vi.fn(), signOut: vi.fn(), ...overrides,
  };
}

function renderBar(session: EnterpriseSessionState, scope: typeof SCOPE | null, logout = vi.fn()) {
  render(
    <I18nProvider initialLang="en">
      <MemoryRouter initialEntries={["/projects"]}>
        <ProductSessionContext.Provider
          value={{ client: { logout } as unknown as EnterpriseClient, session, scope }}>
          <TopBar />
          <aside className="sidebar"><div className="sidebar-foot"><AccountMenu /></div></aside>
        </ProductSessionContext.Provider>
      </MemoryRouter>
    </I18nProvider>,
  );
  return logout;
}

describe("TopBar", () => {
  it("drops the workspace switcher select entirely", () => {
    renderBar(state(), SCOPE);
    expect(screen.queryByRole("combobox")).toBeNull();
    expect(document.querySelector(".workspace-switcher")).toBeNull();
    expect(screen.queryByText("All projects")).toBeNull();
  });

  it("keeps preferences, planning and the account out of the top bar", () => {
    renderBar(state(), SCOPE);
    const bar = document.querySelector(".product-topbar")!;
    expect(bar.querySelector(".workbench-toggle")).toBeNull();
    expect(bar.querySelector(".theme-toggle")).toBeNull();
    expect(bar.querySelector(".language-switcher")).toBeNull();
    expect(bar.querySelector(".user-menu")).toBeNull();
  });

  it("keeps the brand and design-space selector in one product row", () => {
    renderBar(state({ spaces: [space()] }), SCOPE);
    const rows = Array.from(document.querySelectorAll(".topbar-row"));
    expect(rows).toHaveLength(1);
    expect(rows[0]?.querySelector(".brand")?.textContent).toBe("ChipDesign");
    expect(rows[0]?.querySelector(".topbar-spaces")).not.toBeNull();
    expect(rows[0]?.textContent).not.toContain("acme/chip/main");
  });

  it("labels the design-space selector with its display name instead of the raw scope triple", () => {
    renderBar(state({ spaces: [space()] }), SCOPE);
    const trigger = screen.getByRole("button", { name: /Main flow/ }) as HTMLElement;
    expect(trigger.getAttribute("aria-controls")).toBe("workspace-switcher-popover");
    expect(document.body.textContent).not.toContain("acme/chip/main");
  });

  it("asks the user to choose a workspace when none is in scope", () => {
    renderBar(state({ spaces: [space()] }), null);
    expect(screen.getByRole("button", { name: /Choose a design space/ })).toBeTruthy();
    expect(screen.queryByRole("link", { name: "Choose a design space" })).toBeNull();
  });

  it("shows a checking state instead of an empty user menu while the session loads", () => {
    renderBar(state({ loading: true }), SCOPE);
    expect(screen.getByText("Checking session…")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Sign out" })).toBeNull();
  });

  it("restores the X avatar without dropping the account name or menu actions", () => {
    renderBar(state({ data: {
      subject: "user:xtp111", kind: "user", display_name: "xtp111", issuer: "local",
      via: "session", expires_at: null, csrf_token: null, roles: [], spaces: [],
    } }), SCOPE);
    const menu = document.querySelector(".user-menu > summary")!;
    expect(menu.closest(".sidebar-foot")).not.toBeNull();
    expect(menu.querySelector(".user-avatar")?.textContent?.trim()).toBe("X");
    expect(menu.querySelector(".user-menu-name")?.textContent).toBe("xtp111");
    expect(screen.getByRole("link", { name: "Security" })).toBeTruthy();
  });

  it("names the signed-in subject once the session is available", () => {
    renderBar(state({
      data: {
        subject: "user:alice", kind: "user", display_name: "Alice", issuer: "fixture",
        via: "session", expires_at: null, csrf_token: "csrf", roles: [], spaces: [],
      },
    }), SCOPE);
    expect(screen.getAllByText("Alice").length).toBeGreaterThan(0);
    expect(screen.getByRole("button", { name: "Sign out" })).toBeTruthy();
  });

  it("says the session is unavailable rather than pretending to be signed in", () => {
    renderBar(state(), SCOPE);
    expect(screen.getByText("Session unavailable")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Sign out" })).toBeNull();
  });

  it("closes the bottom account menu on Escape and restores focus", () => {
    renderBar(state({ data: {
      subject: "user:alice", kind: "user", display_name: "Alice", issuer: "fixture",
      via: "session", expires_at: null, csrf_token: "csrf", roles: [], spaces: [],
    } }), SCOPE);
    const menu = document.querySelector(".sidebar-account") as HTMLDetailsElement;
    menu.open = true;
    fireEvent.keyDown(window, { key: "Escape" });
    expect(menu.open).toBe(false);
    expect(document.activeElement).toBe(menu.querySelector("summary"));
  });

  it("keeps logout failure visible and retries without dropping the account", async () => {
    const logout = vi.fn().mockRejectedValueOnce(new Error("offline")).mockResolvedValueOnce(undefined);
    const refresh = vi.fn();
    renderBar(state({ refresh, data: {
      subject: "user:alice", kind: "user", display_name: "Alice", issuer: "fixture",
      via: "session", expires_at: null, csrf_token: "csrf", roles: [], spaces: [],
    } }), SCOPE, logout);
    fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
    expect(await screen.findByRole("alert")).toBeTruthy();
    expect(refresh).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
    await vi.waitFor(() => expect(refresh).toHaveBeenCalledTimes(1));
    expect(logout).toHaveBeenCalledTimes(2);
  });
});
