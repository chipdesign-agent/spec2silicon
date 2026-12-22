/**
 * 顶栏第二行的工作区选择器。
 *
 * 用户诉求逐条锁定：
 * 1. 鼠标移到这一行就自动向下滑出面板，不用先点（工作台抽屉同一交互）；
 * 2. 给用户看的是管理员取的显示名，不是 `default / dev` 这类内部标识；
 * 3. 内部路径与治理入口只在管理员角色下出现；
 * 4. 没有名字、没有权限、会话报错时如实说明，不空页面、不假装可选。
 */
import { act, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";

import { ApiError } from "../api/shared";
import type { EnterpriseClient, RoleV3, SpaceViewV3 } from "../api/enterprise";
import type { EnterpriseSessionState } from "../hooks/useEnterpriseSession";
import { I18nProvider } from "../i18n/I18nContext";
import { workspaceHref, type WorkspaceScope } from "../lib/workspaceLink";
import { ProductSessionContext } from "./ProductSessionContext";
import { WorkspaceSwitcher } from "./WorkspaceSwitcher";

const SCOPE: WorkspaceScope = { tenant: "acme", project: "chip", workspace: "main" };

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

function renderSwitcher(spaces: SpaceViewV3[], scope: WorkspaceScope | null, overrides: Partial<EnterpriseSessionState> = {}) {
  const session = state({ spaces, ...overrides });
  const utils = render(
    <I18nProvider initialLang="en">
      <MemoryRouter initialEntries={[scope ? workspaceHref(scope) : "/projects"]}>
        <ProductSessionContext.Provider value={{ client: {} as EnterpriseClient, session, scope }}>
          <WorkspaceSwitcher />
        </ProductSessionContext.Provider>
      </MemoryRouter>
    </I18nProvider>,
  );
  const row = utils.container.querySelector(".topbar-spaces") as HTMLElement;
  return { ...utils, row };
}

/** 悬停即展开：这是用户点名要的行为，键盘聚焦同样展开。 */
function hoverOpen(name: RegExp) {
  fireEvent.mouseEnter(screen.getByRole("button", { name }));
}

describe("WorkspaceSwitcher", () => {
  it("shows the workspace display name instead of the internal id", () => {
    renderSwitcher([space()], SCOPE);
    const trigger = screen.getByRole("button", { name: /Main flow/ }) as HTMLElement;
    expect(trigger.textContent).toContain("Main flow");
    expect(trigger.querySelector(".ws-name-id")).toBeNull();
  });

  it("keeps the trigger compact while the menu exposes full long names", () => {
    const long = "Long design space ".repeat(30);
    renderSwitcher([space({ workspace_name: long, project_name: long })], SCOPE);
    const trigger = screen.getByRole("button", { name: new RegExp("Long design space") });
    expect(trigger.querySelector(".ws-name")?.textContent).toBe(long.trim());
    expect(trigger.querySelector(".ws-project")).toBeNull();
    expect(trigger.querySelector(".ws-caret")).toBeTruthy();
    fireEvent.click(trigger);
    const link = screen.getByRole("link", { name: new RegExp("Long design space") });
    expect(link.textContent).toContain(long.trim());
    expect(link.getAttribute("aria-current")).toBe("true");
    expect(link.querySelector(".ws-check")).toBeTruthy();
  });

  it("slides the list open on hover, without a click", () => {
    renderSwitcher([space(), space({ workspace: "other", workspace_name: "Other flow" })], SCOPE);
    expect(screen.queryByText("Other flow")).toBeNull();
    hoverOpen(/Main flow/);
    const link = screen.getByRole("link", { name: /Other flow/ });
    expect(link.getAttribute("href")).toBe("/workspaces/acme/chip/other");
    // 当前空间标成 aria-current，并且指向自己的首页。
    const current = screen.getByRole("link", { name: /Main flow/ });
    expect(current.getAttribute("aria-current")).toBe("true");
    expect(current.getAttribute("href")).toBe(workspaceHref(SCOPE));
  });

  it("closes a short while after the pointer leaves the row", () => {
    vi.useFakeTimers();
    try {
      const { row } = renderSwitcher([space(), space({ workspace: "other", workspace_name: "Other flow" })], SCOPE);
      hoverOpen(/Main flow/);
      fireEvent.mouseLeave(row);
      // 留一小段缓冲：指针穿过触发器与面板之间的缝隙时不能立刻收。
      expect(screen.queryByText("Other flow")).not.toBeNull();
      act(() => { vi.advanceTimersByTime(300); });
      expect(screen.queryByText("Other flow")).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  it("keeps the raw scope path away from plain members and reveals it to admins", () => {
    const { rerender } = renderSwitcher([space()], SCOPE);
    hoverOpen(/Main flow/);
    expect(document.querySelector(".ws-path")).toBeNull();
    expect(screen.queryByRole("link", { name: "Workspace settings" })).toBeNull();

    rerender(
      <I18nProvider initialLang="en">
        <MemoryRouter initialEntries={[workspaceHref(SCOPE)]}>
          <ProductSessionContext.Provider
            value={{ client: {} as EnterpriseClient, session: state({ spaces: [space({ role: "tenant_admin" })] }), scope: SCOPE }}>
            <WorkspaceSwitcher />
          </ProductSessionContext.Provider>
        </MemoryRouter>
      </I18nProvider>,
    );
    hoverOpen(/Main flow/);
    expect(document.querySelector(".ws-path")?.textContent).toBe("acme/chip/main");
    expect(screen.getByRole("link", { name: "Workspace settings" }).getAttribute("href")).toBe("/settings/workspace/members?space=acme%2Fchip%2Fmain");
  });

  it("marks an unnamed workspace as an id fallback instead of inventing a label", () => {
    renderSwitcher([space({ workspace_name: null })], SCOPE);
    const trigger = screen.getByRole("button", { name: /main/ }) as HTMLElement;
    expect(trigger.querySelector(".ws-name-id")?.textContent).toBe("main");
  });

  it("groups the list by project so same-named spaces stay distinguishable", () => {
    renderSwitcher([
      space(),
      space({ workspace: "other", workspace_name: "Other flow" }),
      space({ project: "boot", project_name: "Boot ROM", workspace: "lab", workspace_name: "Lab" }),
    ], SCOPE);
    hoverOpen(/Main flow/);
    const titles = screen.getAllByText("Chip RTL").map((node) => node.textContent);
    expect(titles.length).toBeGreaterThan(0);
    expect(screen.getByText("Boot ROM")).toBeTruthy();
    expect(screen.getByRole("link", { name: /Lab/ }).getAttribute("href")).toBe("/workspaces/acme/boot/lab");
  });

  it("never renders a blank row for a grant that has no workspace attached", () => {
    renderSwitcher([space({ workspace: null, workspace_name: null, role: "project_admin" })], SCOPE);
    hoverOpen(/main/);
    const hint = screen.getByText(/no workspace attached/);
    expect(hint.closest(".ws-item-disabled")).not.toBeNull();
    // 没有工作区可去，就不能拼出一个可点的空间链接。
    expect(screen.queryByRole("link", { name: /Chip RTL/ })).toBeNull();
    // 分组标题已经交代了项目，管理员还能看到原始路径。
    expect(screen.getByText("Chip RTL").textContent).toBe("Chip RTL");
    expect(document.querySelector(".ws-path")?.textContent).toBe("acme/chip");
  });

  it("tells the user there is nothing to switch to instead of rendering an empty panel", () => {
    renderSwitcher([], SCOPE);
    expect(screen.getByRole("button", { name: /main/ })).toBeTruthy();
    hoverOpen(/main/);
    expect(screen.getByText("No design space is shared with you yet.")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Browse projects" }).getAttribute("href")).toBe("/projects");
  });

  it("says when the address-bar workspace is missing from the accessible list", () => {
    renderSwitcher([space({ workspace: "other", workspace_name: "Other flow" })], SCOPE);
    hoverOpen(/main/);
    expect(screen.getByText(/not on your accessible list/)).toBeTruthy();
    expect(screen.getByText("Other flow")).toBeTruthy();
  });

  it("surfaces the session error verbatim rather than showing a silent empty list", () => {
    renderSwitcher([], SCOPE, { error: new ApiError(503, "STORAGE_UNAVAILABLE", "database is not reachable", null) });
    hoverOpen(/main/);
    expect(screen.getByRole("alert").textContent).toContain("STORAGE_UNAVAILABLE (503)");
  });

  it("closes on Escape and hands focus back to the trigger", () => {
    const { row } = renderSwitcher([space()], SCOPE);
    const trigger = screen.getByRole("button", { name: /Main flow/ }) as HTMLButtonElement;
    fireEvent.click(trigger);
    expect(row.querySelector(".workspace-switcher-popover")).not.toBeNull();
    expect(trigger.getAttribute("aria-expanded")).toBe("true");
    // 焦点此刻就在触发器上，Escape 必须真的关闭：归还焦点引发的 focus 事件不能把它再打开。
    fireEvent.keyDown(trigger, { key: "Escape" });
    expect(row.querySelector(".workspace-switcher-popover")).toBeNull();
    expect(document.activeElement).toBe(trigger);
  });

  it("collapses when focus leaves the row, so a tab-away does not leave a dangling panel", () => {
    const { row } = renderSwitcher([space(), space({ workspace: "other", workspace_name: "Other flow" })], SCOPE);
    const trigger = screen.getByRole("button", { name: /Main flow/ }) as HTMLButtonElement;
    fireEvent.focus(trigger);
    expect(row.querySelector(".workspace-switcher-popover")).not.toBeNull();
    fireEvent.focusOut(trigger, { relatedTarget: document.body });
    expect(row.querySelector(".workspace-switcher-popover")).toBeNull();
  });

  it("closes when the user clicks anywhere outside the row", () => {
    const { row } = renderSwitcher([space()], SCOPE);
    fireEvent.mouseEnter(screen.getByRole("button", { name: /Main flow/ }));
    expect(row.querySelector(".workspace-switcher-popover")).not.toBeNull();
    fireEvent.mouseDown(document.body);
    expect(row.querySelector(".workspace-switcher-popover")).toBeNull();
  });
});
