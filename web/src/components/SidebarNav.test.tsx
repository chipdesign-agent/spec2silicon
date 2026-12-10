/** 三组产品导航：无 scope 时回到 Projects，不伪造工作区，也不暴露旧控制台入口。 */
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";

import type { EnterpriseClient } from "../api/enterprise";
import type { EnterpriseSessionState } from "../hooks/useEnterpriseSession";
import type { WorkspaceScope } from "../lib/workspaceLink";
import { I18nProvider } from "../i18n/I18nContext";
import { ProductSessionContext } from "./ProductSessionContext";
import { SidebarNav } from "./SidebarNav";

const SPACE = { tenant: "acme", project: "chip", workspace: "main" };
const ROOT = "/workspaces/acme/chip/main";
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

describe("SidebarNav", () => {
  it("asks the user to choose a project instead of guessing a workspace", () => {
    renderNav(null);

    expect(hrefOf("Projects")).toBe("/projects");
    expect(hrefOf("Designs")).toBe("/projects");
    expect(hrefOf("Runs")).toBe("/projects");
    expect(hrefOf("Reports")).toBe("/projects");
    expect(screen.getByText("No workspace selected")).toBeTruthy();
  });

  it("links Design, Run and Report pages inside the current workspace", () => {
    renderNav(SPACE, `${ROOT}/designs`);

    expect(hrefOf("Designs")).toBe(`${ROOT}/designs`);
    expect(hrefOf("Runs")).toBe(`${ROOT}/runs`);
    expect(hrefOf("Reports")).toBe(`${ROOT}/reports`);
    // Scope is rendered as: <span>tenant</span> / project / workspace
    expect(screen.getByText("acme")).toBeTruthy();
    expect(screen.getByText(/\/ chip \/ main/)).toBeTruthy();
  });

  it("exposes only the three product navigation groups", () => {
    renderNav(SPACE);

    expect(screen.getByText("Workspace")).toBeTruthy();
    expect(screen.getByText("Verification")).toBeTruthy();
    expect(screen.getByText("Settings")).toBeTruthy();
    expect(screen.queryByText(/Legacy|v2/i)).toBeNull();
    expect(screen.queryByRole("link", { name: "Canvas" })).toBeNull();
    expect(hrefOf("Simulators")).toBe("/settings/profiles");
    expect(hrefOf("EDA Tools")).toBe("/settings/providers");
    expect(hrefOf("Access Control")).toBe("/settings/access");
  });
});
