/** Projects 只聚合当前会话授权可见的 space grants，并只发真实项目创建请求。 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router-dom";

import type { EnterpriseClient, SessionV3, SpaceViewV3 } from "../api/enterprise";
import type { EnterpriseSessionState } from "../hooks/useEnterpriseSession";
import { I18nProvider } from "../i18n/I18nContext";
import { ProductSessionContext } from "../components/ProductSessionContext";
import { ProjectsPage } from "./ProjectsPage";

const workspace = (name: string): SpaceViewV3 => ({
  tenant: "acme",
  tenant_name: "Acme",
  project: "chip",
  project_name: "Chip Project",
  workspace: name,
  workspace_name: name,
  owner: null,
  visibility: "private",
  role: "developer",
});

function renderProjects(spaces: SpaceViewV3[], createProject = vi.fn()) {
  const data: SessionV3 = {
    subject: "user:fixture",
    kind: "user",
    display_name: "Fixture User",
    issuer: "local",
    via: "local",
    expires_at: null,
    csrf_token: null,
    roles: [],
    spaces,
  };
  const refresh = vi.fn();
  const session: EnterpriseSessionState = {
    data,
    error: null,
    loading: false,
    refresh,
    needsLogin: false,
    spaces,
    login: vi.fn(),
    signOut: vi.fn(),
  };
  const client = { createProject } as unknown as EnterpriseClient;
  render(
    <I18nProvider initialLang="en">
      <MemoryRouter>
        <ProductSessionContext.Provider value={{ client, session, scope: null }}>
          <ProjectsPage />
        </ProductSessionContext.Provider>
      </MemoryRouter>
    </I18nProvider>,
  );
  return { createProject, refresh };
}

describe("ProjectsPage", () => {
  it("groups duplicate workspace grants into one project and links each workspace", () => {
    renderProjects([workspace("main"), workspace("main"), workspace("experimental")]);

    expect(screen.getAllByRole("heading", { name: "Chip Project" })).toHaveLength(1);
    expect(screen.getByRole("link", { name: /main/ }).getAttribute("href")).toBe("/workspaces/acme/chip/main");
    expect(screen.getByRole("link", { name: /experimental/ }).getAttribute("href")).toBe("/workspaces/acme/chip/experimental");
    expect(screen.getByText("2 workspaces · developer")).toBeTruthy();
  });

  it("shows an honest empty state when no project grants are visible", () => {
    renderProjects([]);

    expect(screen.getByRole("heading", { name: "Welcome to ChipDesign" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "New project" })).toBeNull();
  });

  it("creates a project through the v3 client and refreshes the authorized spaces", async () => {
    const createProject = vi.fn().mockResolvedValue({ ok: true, detail: "created" });
    const tenantAdmin: SpaceViewV3 = { ...workspace("main"), project: null, project_name: null, workspace: null, workspace_name: null, role: "tenant_admin" };
    const { refresh } = renderProjects([tenantAdmin], createProject);

    // Open the create form first
    fireEvent.click(screen.getByRole("button", { name: "New project" }));

    fireEvent.change(screen.getByLabelText("Tenant"), { target: { value: "acme" } });
    fireEvent.change(screen.getByLabelText("Project key"), { target: { value: "next-chip" } });
    fireEvent.click(screen.getByRole("button", { name: "Create project" }));

    await waitFor(() => expect(createProject).toHaveBeenCalledWith({ tenant: "acme", project: "next-chip", display_name: undefined }));
    expect(await screen.findByText("Project next-chip created successfully.")).toBeTruthy();
    expect(refresh).toHaveBeenCalled();
  });
});
