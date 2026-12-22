/**
 * Projects 页口径：
 * - 只聚合当前会话授权可见的 space grants，只发真实创建请求；
 * - 一个项目就是一个工作区：建项目必须同名建出工作区，卡片直接进入它；
 * - 标识非法时提前拦住，服务端 422 的字段级原因必须摊出来
 *   （用户反馈的「创建新项目显示检验项目失败」就是只看见了「请求校验失败」）。
 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { MemoryRouter, useLocation } from "react-router-dom";

import { createEnterpriseClient, type EnterpriseClient, type SessionV3, type SpaceViewV3 } from "../api/enterprise";
import { ApiError } from "../api/shared";
import type { EnterpriseSessionState } from "../hooks/useEnterpriseSession";
import { I18nProvider } from "../i18n/I18nContext";
import { ProductSessionContext } from "../components/ProductSessionContext";
import { ProjectsPage } from "./ProjectsPage";

const workspace = (name: string, overrides: Partial<SpaceViewV3> = {}): SpaceViewV3 => ({
  tenant: "acme",
  tenant_name: "Acme",
  project: "chip",
  project_name: "Chip Project",
  workspace: name,
  workspace_name: name,
  owner: null,
  visibility: "private",
  role: "developer",
  ...overrides,
});

const tenantAdmin = (): SpaceViewV3 => ({
  ...workspace("main"),
  project: null,
  project_name: null,
  workspace: null,
  workspace_name: null,
  role: "tenant_admin",
});

function Probe() {
  const location = useLocation();
  return <p data-testid="location">{location.pathname}</p>;
}

function renderProjects(
  spaces: SpaceViewV3[],
  client: Partial<EnterpriseClient> = {},
  roles: SessionV3['roles'] = [],
) {
  const data: SessionV3 = {
    subject: "user:fixture",
    kind: "user",
    display_name: "Fixture User",
    issuer: "local",
    via: "local",
    expires_at: null,
    csrf_token: null,
    roles,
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
  render(
    <I18nProvider initialLang="en">
      <MemoryRouter>
        <ProductSessionContext.Provider value={{ client: client as EnterpriseClient, session, scope: null }}>
          <ProjectsPage />
          <Probe />
        </ProductSessionContext.Provider>
      </MemoryRouter>
    </I18nProvider>,
  );
  return { refresh };
}

it('管理员确认软删除并以最新版本从回收站恢复', async () => {
  const row = { tenant_id: 'acme', project_id: 'chip', display_name: 'Chip', state: 'active' as const,
    revision: 0, pending_jobs: 0, leases: 0 };
  const trash = { ...row, state: 'trash' as const, revision: 1 };
  const resourceProjects = vi.fn().mockResolvedValueOnce([row]).mockResolvedValueOnce([trash])
    .mockResolvedValue([{ ...row, revision: 2 }]);
  const changeProject = vi.fn().mockResolvedValue({ ok: true });
  const confirm = vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true);
  try {
    const { refresh } = renderProjects([tenantAdmin()], { resourceProjects, changeProject },
      [{ tenant: 'acme', project: null, workspace: null, owner: null, level: 'tenant', role: 'tenant_admin' }]);
    fireEvent.click(screen.getByText('Resource management & recycle bin'));
    const move = await screen.findByText('Move to recycle bin');
    fireEvent.click(move);
    expect(changeProject).not.toHaveBeenCalled();
    fireEvent.click(move);
    fireEvent.click(await screen.findByText('Recycle bin (1)'));
    expect(changeProject).toHaveBeenCalledWith(row, 'trash');
    fireEvent.click(await screen.findByText('Restore'));
    await screen.findByText('Active (1)');
    expect(changeProject).toHaveBeenLastCalledWith(trash, 'active');
    expect(refresh).toHaveBeenCalledTimes(2);
  } finally {
    confirm.mockRestore();
  }
});

function openForm() {
  fireEvent.click(screen.getByRole("button", { name: "New project" }));
}

describe("ProjectsPage", () => {
  it("opens the project through its single workspace and marks extra ones as legacy", () => {
    renderProjects([workspace("chip"), workspace("experimental"), workspace("main")]);

    // 同名工作区（1:1 规范）才是主入口，不再把用户丢给「先挑一个工作区」。
    expect(screen.getByRole("link", { name: "Open project" }).getAttribute("href"))
      .toBe("/workspaces/acme/chip/chip");
    const extraWorkspaces = screen.getByText(/Legacy extra workspace\(s\): 2/);
    fireEvent.click(extraWorkspaces);
    expect(screen.getByRole("link", { name: /experimental/ }).getAttribute("href"))
      .toBe("/workspaces/acme/chip/experimental");
  });

  it("offers to create the missing workspace instead of linking into a dead path", () => {
    renderProjects([{ ...workspace("chip"), workspace: null, workspace_name: null }]);

    expect(screen.queryByRole("link", { name: "Open project" })).toBeNull();
    expect(screen.getByRole("button", { name: "Create workspace" })).toBeTruthy();
  });

  it("shows an honest empty state when no project grants are visible", () => {
    renderProjects([]);

    expect(screen.getByRole("heading", { name: "Welcome to ChipDesign" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "New project" })).toBeNull();
  });

  it("only offers tenants the session can actually create projects in", () => {
    renderProjects([tenantAdmin(), workspace("main", { role: "developer" })]);
    openForm();

    expect(screen.queryByLabelText("Team")).toBeNull();
    expect(screen.getByLabelText("Name")).toBeTruthy();
    expect(screen.queryByLabelText("Project key")).toBeNull();
  });

  it("creates the project and its 1:1 workspace, then opens that workspace", async () => {
    const createSpace = vi.fn().mockResolvedValue({ tenant: 'acme', project: 'next-chip', workspace: 'next-chip' });
    const { refresh } = renderProjects([tenantAdmin()], { access: { ...createEnterpriseClient().access, createSpace } });
    openForm();
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Next chip' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create project' }));
    await waitFor(() => expect(createSpace).toHaveBeenCalledWith({ tenant: 'acme', display_name: 'Next chip', visibility: 'private' }, expect.any(String)));
    expect(refresh).toHaveBeenCalled();
    await waitFor(() => expect(screen.getByTestId('location').textContent).toBe('/workspaces/acme/next-chip/next-chip'));
  });

  it('does not swallow conflicts or navigate into another existing workspace', async () => {
    const createSpace = vi.fn().mockRejectedValue(new ApiError(409, 'CONFLICT', 'Project already exists', null));
    renderProjects([tenantAdmin()], { access: { ...createEnterpriseClient().access, createSpace } });
    openForm();
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Duplicate' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create project' }));
    expect(await screen.findByText(/Project already exists/)).toBeTruthy();
    expect(screen.getByTestId('location').textContent).toBe('/');
  });

  it("reports a workspace failure honestly instead of claiming the project is ready", async () => {
    const createSpace = vi.fn().mockRejectedValue(new ApiError(500, 'INTERNAL', 'database unavailable', null));
    renderProjects([tenantAdmin()], { access: { ...createEnterpriseClient().access, createSpace } });
    openForm();
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Halfway' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create project' }));
    expect(await screen.findByText('INTERNAL: database unavailable')).toBeTruthy();
    expect(screen.getByTestId('location').textContent).toBe('/');
    fireEvent.click(screen.getByRole('button', { name: 'Create project' }));
    await waitFor(() => expect(createSpace).toHaveBeenCalledTimes(2));
    expect(createSpace.mock.calls[0]![1]).toBe(createSpace.mock.calls[1]![1]);
  });

  it("blocks an invalid project key with the server rule instead of a bare validation error", async () => {
    const createSpace = vi.fn();
    renderProjects([tenantAdmin()], { access: { ...createEnterpriseClient().access, createSpace } });
    openForm();
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Demo project' } });
    const details = screen.getByText('Advanced identifier').closest('details')!;
    details.open = true;
    fireEvent(details, new Event('toggle'));
    fireEvent.change(screen.getByLabelText('Project ID'), { target: { value: 'Demo Proj' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create project' }));
    expect((screen.getByRole('button', { name: 'Create project' }) as HTMLButtonElement).disabled).toBe(true);
    expect(createSpace).not.toHaveBeenCalled();
  });

  it("surfaces the 422 field reason the server put in context.errors", async () => {
    const createSpace = vi.fn().mockRejectedValue(new ApiError(422, "INVALID_REQUEST", "请求校验失败", {
      errors: [{ loc: ["body", "project"], msg: "Value error, 必须是 1..24 位小写字母/数字/下划线/连字符，且以字母或数字开头", type: "value_error" }],
    }));
    renderProjects([tenantAdmin()], { access: { ...createEnterpriseClient().access, createSpace } });
    openForm();

    // 绕过前端规则：手动设值 + 关掉原生校验，模拟前后端规则不一致时仍要给出原因。
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Project' } });
    const field = screen.getByLabelText("Project ID") as HTMLInputElement;
    fireEvent.change(field, { target: { value: "ok-key" } });
    field.setCustomValidity("");
    fireEvent.click(screen.getByRole("button", { name: "Create project" }));

    expect(await screen.findByText(/project: 必须是 1\.\.24 位/)).toBeTruthy();
    expect(field.maxLength).toBe(24);
  });
});
