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
import { MemberAccess } from "./MemberAccess";
import { I18nProvider } from "../../i18n/I18nContext";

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
  managedRows?: typeof memberRows;
  onGrant?: (init: RequestInit) => Response;
  onVisibility?: (init: RequestInit) => Response;
  onChanged?: () => void;
};

const VISIBILITY_URL = "/api/v3/workspaces/visibility";

function mount(options: MountOptions) {
  const respond = (url: string, init: RequestInit): Response => {
    const method = init.method ?? "GET";
    if (url === `${base}/members`) return json({ items: memberRows, total: memberRows.length });
    if (url === "/api/v3/memberships/resolve") return json({ subject: "user:local-123", username: "alex" });
    if (url.startsWith("/api/v3/memberships?") && method === "GET") return json({ items: options.managedRows ?? [], total: options.managedRows?.length ?? 0 });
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
      <I18nProvider initialLang="en">
      <MemberAccess
        client={client}
        session={{ subject: options.subject ?? LOCAL, kind:"user", via:"session", issuer:"", display_name:null,
          expires_at:null, csrf_token:null, spaces:options.view ? [options.view] : [], roles:options.roles ?? [] }}
        current={space}
        onChanged={options.onChanged ?? (() => undefined)}
        notify={vi.fn()}
      />
      </I18nProvider>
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

function rowOf(subject: string): HTMLElement {
  return screen.getByText(subject).closest("tr") as HTMLElement;
}

async function addMember() {
  fireEvent.click(await screen.findByRole("button", { name:"Add member" }));
  fireEvent.change(screen.getByLabelText("Username"), {target:{value:"alex"}});
  fireEvent.click(screen.getByRole("button",{name:"Next"}));
  return screen.findByRole("radio",{name:"Viewer"});
}

it("checks the account and waits for explicit confirmation before granting a workspace role", async () => {
  const onChanged = vi.fn();
  const {requests} = mount({ subject: OWNER, view:viewFor({role:"developer"}), onChanged });
  await screen.findByText(PEER);
  expect(within(rowOf(PEER)).getByRole("button",{name:"Remove"})).toBeTruthy();
  expect(within(rowOf(OWNER)).queryByRole("button",{name:"Remove"})).toBeNull();
  const viewer = await addMember();
  expect(screen.getAllByRole("radio")).toHaveLength(2);
  expect(screen.getByRole("radio",{name:"Developer"})).toBeTruthy();
  fireEvent.click(viewer);
  fireEvent.click(screen.getByRole("button",{name:"Review permissions"}));
  const writes = () => requests().filter(r => r.url === "/api/v3/memberships");
  expect(writes()).toHaveLength(0);
  fireEvent.click(screen.getByRole("button",{name:"Confirm access"}));
  await waitFor(() => expect(onChanged).toHaveBeenCalledTimes(1));
  expect(writes()).toHaveLength(1);
  expect(JSON.parse(String(writes()[0]?.init.body))).toEqual({...space,subject:"user:local-123",role:"viewer",expected_role:"absent"});
});

it("a project administrator cannot manage another owner's workspace, but can choose the project", async () => {
  const {requests} = mount({roles:[projectAdminRole], view:viewFor()});
  await screen.findByText(PEER);
  expect(screen.queryByRole("button",{name:"Add member"})).toBeNull();
  expect(within(rowOf(PEER)).queryByRole("button",{name:"Remove"})).toBeNull();
  expect(within(rowOf(LOCAL)).getByRole("button",{name:"Leave"})).toBeTruthy();
  fireEvent.click(screen.getByRole("combobox"));
  expect(screen.getAllByRole("option")).toHaveLength(2);
  fireEvent.click(screen.getByRole("option", { name: /Project/ }));
  await screen.findByText("No direct members.");
  await addMember();
  expect(screen.queryByRole("radio",{name:"Team administrator"})).toBeNull();
  fireEvent.click(screen.getByRole("radio",{name:"Project administrator"}));
  fireEvent.click(screen.getByRole("button",{name:"Review permissions"}));
  fireEvent.click(screen.getByRole("button",{name:"Confirm access"}));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  const grant = requests().find(r => r.url === "/api/v3/memberships");
  expect(JSON.parse(String(grant?.init.body))).toMatchObject({tenant:"local",project:"default",workspace:null,role:"project_admin"});
});

it("allows a user to leave their own direct project membership", async () => {
  const projectMember = [{
    subject: LOCAL, role: "developer" as const, source: "manual", scope_key: "local/default",
  }];
  const {requests} = mount({roles:[projectAdminRole], view:viewFor(), managedRows:projectMember});
  await screen.findByText(PEER);
  fireEvent.click(screen.getByRole("combobox"));
  fireEvent.click(screen.getByRole("option", { name: /Project/ }));
  const row = await screen.findByText(LOCAL).then(element => element.closest("tr") as HTMLElement);
  fireEvent.click(within(row).getByRole("button",{name:"Leave"}));
  fireEvent.click(screen.getByRole("button",{name:"Confirm removal"}));
  await waitFor(() => expect(requests().some(request => request.url.includes("/api/v3/memberships?")
    && request.init.method === "DELETE")).toBe(true));
});

it("does not let a tenant-level project administrator grant team access", async () => {
  mount({roles:[{...projectAdminRole,level:"tenant",project:null}],view:viewFor()});
  await screen.findByText(PEER);
  expect(screen.queryByRole("option",{name:/Team/})).toBeNull();
});

it("shows no grant affordance to a plain shared reader", async () => {
  mount({ subject: LOCAL, view: viewFor() });
  await screen.findByText(PEER);
  expect(screen.queryByRole("button",{name:"Add member"})).toBeNull();
  expect(screen.queryByRole("button",{name:"Change role"})).toBeNull();
  fireEvent.click(screen.getByRole("combobox"));
  expect(screen.getAllByRole("option")).toHaveLength(1);
});

it("cancelling a reviewed removal sends no request, confirmed removal pins the previous role", async () => {
  const {requests} = mount({subject:OWNER,view:viewFor({role:"developer"})});
  await screen.findByText(PEER);
  const remove = () => fireEvent.click(within(rowOf(PEER)).getByRole("button",{name:"Remove"}));
  remove();
  fireEvent.click(screen.getByRole("button",{name:"Cancel"}));
  expect(requests().some(r => r.init.method === "DELETE")).toBe(false);
  remove();
  fireEvent.click(screen.getByRole("button",{name:"Confirm removal"}));
  await waitFor(() => expect(requests().find(r => r.init.method === "DELETE")?.url).toContain("expected_role=viewer"));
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

  fireEvent.click(within(rowOf(PEER)).getByRole("button",{name:"Change role"}));
  fireEvent.click(screen.getByRole("radio",{name:"Developer"}));
  fireEvent.click(screen.getByRole("button",{name:"Review permissions"}));
  fireEvent.click(screen.getByRole("button",{name:"Confirm access"}));
  await waitFor(() => expect(screen.getByText(/ACCESS_DENIED/)).toBeTruthy());
  expect(seen).toHaveLength(1);
  const payload = JSON.parse(String(seen[0]?.body)) as { workspace: string | null; role: string };
  expect(payload.workspace).toBe(space.workspace);
  expect(payload).toMatchObject({subject:PEER,expected_role:"viewer",role:"developer"});
  expect(screen.getByRole("dialog")).toBeTruthy();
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
  fireEvent.click(screen.getByRole("button",{name:"Confirm change"}));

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
  fireEvent.click(screen.getByRole("button",{name:"Confirm change"}));

  await waitFor(() => expect(screen.getByText(/RESOURCE_NOT_FOUND/)).toBeTruthy());
  expect(onChanged).not.toHaveBeenCalled();
});
