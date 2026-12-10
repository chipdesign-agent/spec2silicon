/**
 * 工作区治理面板的权限判定：前端只“提前禁用”，依据必须与服务端一致。
 *
 * 要钉住的边界（Phase 1.1）：
 * - 工作区层的成员管理归所有者；服务端在 workspace 层最高只给 developer，
 *   因此这里绝不能再拿工作区访问级别去比 project_admin（永远为假的门槛）；
 * - 项目管理员可以按项目/团队层授予，但不能替他人增删某个个人工作区的成员；
 * - 任何人都能退出自己的成员关系；
 * - 服务端的 403 原样展示，不翻译成“功能不可用”。
 *
 * Phase 1.2 / Stage E 补充一组：可见性开关只有在服务端确实接受后才请求会话刷新，
 * 因为 ``EnterprisePage`` 把 ``onChanged`` 接到自己那份 ``useEnterpriseSession`` 的
 * ``refresh`` 上——这是本页收敛的唯一途径。
 */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { expect, it, vi } from "vitest";

import { createEnterpriseClient, type RoleViewV3, type SpaceViewV3 } from "../../api/enterprise";
import { SpaceGovernance } from "./SpaceGovernance";

const space = { tenant: "local", project: "default", workspace: "peer-shared" };
const base = `/api/v3/workspaces/${space.tenant}/${space.project}/${space.workspace}`;
const OWNER = "user:peer-accept";
const PEER = "user:other";
const LOCAL = "user:local";

const scopeKey = `${space.tenant}/${space.project}/${space.workspace}`;

const memberRows = [
  { subject: OWNER, role: "developer" as const, source: "manual", scope_key: scopeKey },
  { subject: PEER, role: "viewer" as const, source: "manual", scope_key: scopeKey },
  { subject: LOCAL, role: "developer" as const, source: "manual", scope_key: scopeKey },
];

const projectAdminRole: RoleViewV3 = {
  tenant: "local", project: "default", workspace: null, owner: null,
  level: "project", role: "project_admin",
};

function viewFor(overrides: Partial<SpaceViewV3> = {}): SpaceViewV3 {
  return {
    tenant: "local", tenant_name: "Local", project: "default", project_name: "Default",
    workspace: "peer-shared", workspace_name: "Peer", owner: OWNER,
    visibility: "shared", role: "viewer", ...overrides,
  };
}

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

type MountOptions = {
  view: SpaceViewV3 | null;
  roles?: RoleViewV3[];
  subject?: string;
  onGrant?: (init: RequestInit) => Response;
  onVisibility?: (init: RequestInit) => Response;
  onChanged?: () => void;
};

const VISIBILITY_URL = "/api/v3/workspaces/visibility";

function mount(options: MountOptions) {
  const respond = (url: string, init: RequestInit): Response => {
    const method = init.method ?? "GET";
    if (url === `${base}/members`) return json({ items: memberRows, total: memberRows.length });
    if (url === `${base}/legacy-runs`) return json({ items: [], total: 0 });
    if (url === VISIBILITY_URL && method === "POST") {
      return options.onVisibility ? options.onVisibility(init) : json({ detail: "updated" });
    }
    if (url === "/api/v3/memberships" && method === "POST") {
      return options.onGrant ? options.onGrant(init) : json({ detail: "granted" }, 201);
    }
    if (url.startsWith("/api/v3/memberships?") && method === "DELETE") {
      return json({ detail: "revoked" });
    }
    throw new Error(`unhandled ${method} ${url}`);
  };
  const fetchImpl = vi.fn<typeof fetch>(async (input, init = {}) => {
    const url = String(input);
    if (init.signal?.aborted) throw new DOMException("aborted", "AbortError");
    return respond(url, init);
  });
  const client = createEnterpriseClient({ fetchImpl });
  render(
    <MemoryRouter>
      <SpaceGovernance
        client={client}
        roles={options.roles ?? []}
        subject={options.subject ?? LOCAL}
        space={space}
        view={options.view}
        onChanged={options.onChanged ?? (() => undefined)}
        notify={vi.fn()}
      />
    </MemoryRouter>,
  );
  return {
    requests: () =>
      fetchImpl.mock.calls.map((entry) => ({
        url: String(entry[0]),
        init: (entry[1] ?? {}) as RequestInit,
      })),
  };
}

/** 成员面板里的授予表单：按提交按钮定位，避免和令牌表单混在一起。 */
function grantForm(): HTMLElement {
  const button = screen.getByRole("button", { name: /^Grant$/ }) as HTMLElement;
  return (button.closest("form") ?? document.createElement("form")) as HTMLElement;
}

function rowOf(subject: string): HTMLElement {
  return screen.getByText(subject).closest("tr") as HTMLElement;
}

function optionValues(select: HTMLElement): string[] {
  return Array.from((select as HTMLSelectElement).options).map((item) => item.textContent ?? "");
}

it("lets the workspace owner manage workspace-scope members", async () => {
  mount({
    subject: OWNER,
    view: viewFor({ owner: OWNER, role: "developer" }),
  });
  await waitFor(() => expect(screen.getByText(PEER)).toBeTruthy());

  const form = grantForm();
  const scopes = within(form).getByLabelText("Grant at") as HTMLSelectElement;
  expect(scopes.disabled).toBe(false);
  // 工作区层的入口必须出现：这是所有者确实有权的层级。
  expect(optionValues(scopes)).toContain("This workspace");

  const roles = within(form).getByLabelText("Role") as HTMLSelectElement;
  // 不得超过所有者自身的访问级别（服务端 ceiling 同口径）：只有 viewer/developer。
  expect(optionValues(roles)).toEqual(["viewer", "developer"]);

  expect(within(rowOf(PEER)).getByRole("button", { name: "Revoke" }).hasAttribute("disabled")).toBe(false);
});

it("does not read a workspace access level as project_admin", async () => {
  // 一个项目管理员看到的是共享工作区：工作区访问级别仍是 viewer。
  // 旧实现拿 viewer 去比 project_admin，既判定“无成员管理权”，又提示
  // “需要本工作区的 project_admin”——而这个层级根本绑不出 project_admin。
  mount({
    subject: LOCAL,
    roles: [projectAdminRole],
    view: viewFor({ owner: OWNER, role: "viewer" }),
  });
  await waitFor(() => expect(screen.getByText(PEER)).toBeTruthy());

  const form = grantForm();
  const scopes = within(form).getByLabelText("Grant at") as HTMLSelectElement;
  // 项目/团队层按各自的绑定判定，工作区层只对所有者开放。
  expect(optionValues(scopes)).toEqual(["Project"]);

  expect(within(rowOf(PEER)).getByRole("button", { name: "Revoke" }).hasAttribute("disabled")).toBe(true);
  // 自助退出始终可用。
  expect(within(rowOf(LOCAL)).getByRole("button", { name: "Revoke" }).hasAttribute("disabled")).toBe(false);
});

it("shows no grant affordance to a plain shared reader", async () => {
  mount({ subject: LOCAL, view: viewFor({ owner: OWNER, role: "viewer" }) });
  await waitFor(() => expect(screen.getByText(PEER)).toBeTruthy());

  const form = grantForm();
  expect((within(form).getByLabelText("Subject") as HTMLInputElement).disabled).toBe(true);
  expect((within(form).getByLabelText("Grant at") as HTMLSelectElement).disabled).toBe(true);
  expect(screen.getByText(/Workspace rows are managed by the workspace owner/)).toBeTruthy();
});

it("surfaces the server refusal verbatim instead of inventing success", async () => {
  const seen: RequestInit[] = [];
  mount({
    subject: OWNER,
    view: viewFor({ owner: OWNER, role: "developer" }),
    onGrant: (init) => {
      seen.push(init);
      return json({ code: "ACCESS_DENIED", message: "不能给自己提升权限" }, 403);
    },
  });
  await waitFor(() => expect(screen.getByText(PEER)).toBeTruthy());

  const form = grantForm();
  fireEvent.change(within(form).getByLabelText("Subject"), { target: { value: OWNER } });
  fireEvent.submit(form);

  await waitFor(() => expect(screen.getByText(/ACCESS_DENIED/)).toBeTruthy());
  expect(seen).toHaveLength(1);
  const payload = JSON.parse(String(seen[0]?.body)) as { workspace: string | null; role: string };
  expect(payload.workspace).toBe(space.workspace);
  expect(screen.queryByText(/Membership granted/)).toBeNull();
});

it("asks the session to refresh once the server accepted the visibility change", async () => {
  const onChanged = vi.fn();
  const bodies: unknown[] = [];
  mount({
    subject: OWNER,
    view: viewFor({ owner: OWNER, role: "developer", visibility: "shared" }),
    onChanged,
    onVisibility: (init) => {
      bodies.push(JSON.parse(String(init.body)));
      return json({ detail: "updated" });
    },
  });
  fireEvent.click(await screen.findByRole("button", { name: "Make private" }));

  await waitFor(() => expect(onChanged).toHaveBeenCalledTimes(1));
  expect(bodies).toEqual([{ ...space, visibility: "private" }]);
});

it("keeps the session untouched when the server refused the visibility change", async () => {
  // 不乐观刷新：否则界面会展示一份服务端并没有接受的清单。
  const onChanged = vi.fn();
  mount({
    subject: OWNER,
    view: viewFor({ owner: OWNER, role: "developer", visibility: "shared" }),
    onChanged,
    onVisibility: () => json(
      { code: "RESOURCE_NOT_FOUND", message: "工作区不存在或不属于当前所有者" }, 404,
    ),
  });
  fireEvent.click(await screen.findByRole("button", { name: "Make private" }));

  await waitFor(() => expect(screen.getByText(/RESOURCE_NOT_FOUND/)).toBeTruthy());
  expect(onChanged).not.toHaveBeenCalled();
});
