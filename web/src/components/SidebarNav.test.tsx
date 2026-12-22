/**
 * 侧栏导航：按 EDA 工作台分区（设计 / 验证与执行 / 设置），可折叠，不暴露旧控制台入口。
 *
 * 关键约束：设计画布、物理设计、验证任务都是 **设计级** 路由，必须拼 designId。
 * 只有「最近打开的设计」属于当前空间时才深链到该设计；否则指向设计列表并说明
 * 要先挑一个设计——绝不能凭空造 design id，那会稳定 404（用户点名要画布入口，
 * 所以这里的取舍是「可发现 + 不死链」，不是「不出现」）。
 */
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { EnterpriseClient } from "../api/enterprise";
import type { EnterpriseSessionState } from "../hooks/useEnterpriseSession";
import { RECENT_DESIGN_KEY, type WorkspaceScope } from "../lib/workspaceLink";
import { I18nProvider } from "../i18n/I18nContext";
import { ProductSessionContext } from "./ProductSessionContext";
import { SidebarNav } from "./SidebarNav";

const SPACE = { tenant: "acme", project: "chip", workspace: "main" };
const ROOT = "/workspaces/acme/chip/main";
const DESIGN_ID = "d".repeat(32);
const session: EnterpriseSessionState = {
  data: null,
  error: null,
  loading: false,
  refresh: vi.fn(),
  needsLogin: false,
  spaces: [],
  login: vi.fn(),
  signOut: vi.fn(),
};

function renderNav(scope: WorkspaceScope | null, path = "/projects") {
  return render(
    <I18nProvider initialLang="en">
      <MemoryRouter initialEntries={[path]}>
        <ProductSessionContext.Provider value={{ client: {} as EnterpriseClient, session, scope }}>
          <SidebarNav />
        </ProductSessionContext.Provider>
      </MemoryRouter>
    </I18nProvider>,
  );
}

function hrefOf(name: string): string | null {
  return screen.getByRole("link", { name }).getAttribute("href");
}

function rememberDesign(designId: string, scope: WorkspaceScope = SPACE) {
  window.localStorage.setItem(RECENT_DESIGN_KEY, JSON.stringify({ scope, designId }));
}

beforeEach(() => {
  window.localStorage.clear();
});

describe("SidebarNav", () => {
  it("asks the user to choose a project instead of guessing a workspace", () => {
    renderNav(null);

    expect(hrefOf("Projects")).toBe("/projects");
    expect(hrefOf("Designs")).toBe("/projects");
    expect(hrefOf("Runs")).toBe("/projects");
    expect(hrefOf("Evidence")).toBe("/projects");
    // 设计空间只在顶栏显示，侧栏不印内部三元组。
    expect(screen.queryByText("Design space")).toBeNull();
    expect(screen.queryByText(/acme/)).toBeNull();
  });

  it("links design, run and evidence pages inside the current workspace", () => {
    renderNav(SPACE, `${ROOT}/designs`);

    expect(hrefOf("Designs")).toBe(`${ROOT}/designs`);
    expect(hrefOf("Runs")).toBe(`${ROOT}/runs`);
    expect(hrefOf("Evidence")).toBe(`${ROOT}/reports`);
    expect(document.querySelector(".sidebar-foot")).not.toBeNull();
  });

  it("always offers the canvas entry, pointing at the design list until one is open", () => {
    renderNav(SPACE, `${ROOT}/designs`);

    // 没有「最近打开的设计」时不给死链，但入口必须在，并且说明下一步。
    expect(hrefOf("Design canvas")).toBe(`${ROOT}/designs?open=canvas`);
    expect(hrefOf("Physical design")).toBe(`${ROOT}/designs?open=implementation`);
    expect(hrefOf("Verification tasks")).toBe(`${ROOT}/tasks`);
  });

  it("deep-links the canvas of the design the user last opened in this workspace", () => {
    rememberDesign(DESIGN_ID);
    renderNav(SPACE, `${ROOT}/designs`);

    expect(hrefOf("Design canvas")).toBe(`${ROOT}/designs/${DESIGN_ID}/canvas`);
    expect(hrefOf("Physical design")).toBe(`${ROOT}/designs/${DESIGN_ID}/implementation`);
    expect(hrefOf("Verification tasks")).toBe(`${ROOT}/tasks`);
  });

  it("refuses to deep-link a remembered design from another workspace", () => {
    rememberDesign(DESIGN_ID, { tenant: "other", project: "chip", workspace: "main" });
    renderNav(SPACE, `${ROOT}/designs`);

    const deadLinks = screen.getAllByRole("link")
      .filter((link) => (link.getAttribute("href") ?? "").includes(DESIGN_ID));
    expect(deadLinks).toHaveLength(0);
    expect(hrefOf("Design canvas")).toBe(`${ROOT}/designs?open=canvas`);
  });

  it("keeps a single settings entry in the footer and no legacy console entry", () => {
    renderNav(SPACE);

    expect(screen.getByText("Design workbench")).toBeTruthy();
    expect(screen.getByText("Run & evidence")).toBeTruthy();
    expect(screen.getByText("Settings")).toBeTruthy();
    expect(screen.queryByText(/Legacy|v2/i)).toBeNull();
    expect(hrefOf("Settings")).toBe("/settings");
    expect(screen.getAllByRole("link", { name: "Settings" })).toHaveLength(1);
    expect(screen.queryByRole("link", { name: "Simulators" })).toBeNull();
    expect(screen.queryByRole("link", { name: "Workspace settings" })).toBeNull();
  });

  it.each(["/settings", "/settings/model", "/settings/account/security", "/settings/admin/users"])("highlights the unified settings entry at %s", path => {
    renderNav(SPACE, path);
    expect(screen.getByRole("link", { name: "Settings" }).getAttribute("aria-current")).toBe("page");
  });

  it("collapses to an icon rail and keeps every entry reachable", () => {
    renderNav(SPACE, `${ROOT}/designs`);
    const aside = document.querySelector(".sidebar") as HTMLElement;
    const toggle = screen.getByRole("button", { name: "Collapse navigation" }) as HTMLButtonElement;

    expect(toggle.getAttribute("aria-expanded")).toBe("true");
    fireEvent.click(toggle);

    expect(aside.className).toContain("sidebar-collapsed");
    expect(screen.getByRole("button", { name: "Expand navigation" })).toBeTruthy();
    // 折叠只是收起文字：链接、href 和可访问名都还在。
    expect(hrefOf("Design canvas")).toBe(`${ROOT}/designs?open=canvas`);
    expect(screen.getByRole("link", { name: "Runs" }).getAttribute("title")).toBe("Runs");
  });

  it("remembers the collapsed rail across renders instead of resetting on navigation", () => {
    renderNav(SPACE, `${ROOT}/designs`);
    fireEvent.click(screen.getByRole("button", { name: "Collapse navigation" }));
    expect(window.localStorage.getItem("cda.sidebar.collapsed.v1")).toBe("1");

    // 重新挂载（换页面）后仍是折叠态。
    cleanup();
    renderNav(SPACE, `${ROOT}/runs`);
    expect((document.querySelector(".sidebar") as HTMLElement).className).toContain("sidebar-collapsed");
  });
});
