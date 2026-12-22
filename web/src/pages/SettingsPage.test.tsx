/**
 * 设置页接线（阶段 7）：个人/租户分区、密钥遮罩、写路径与只读状态。
 *
 * 这里的 HTTP 夹具只验证前端接线与请求形状（路径、作用域、载荷省略规则）；
 * 真实存储、鉴权与密文由后端单元/集成测试覆盖，不能把本文件当成服务端证据。
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import type {
  ModelConnections,
  ProviderListV3,
  SessionV3,
  SettingSpecV3,
  SettingsListV3,
} from "../api/enterprise";
import { SettingsPage } from "./SettingsPage";
import { I18nProvider } from "../i18n/I18nContext";

const SESSION: SessionV3 = {
  subject: "alice",
  kind: "user",
  display_name: null,
  issuer: "https://idp.example",
  via: "session",
  expires_at: null,
  csrf_token: "csrf-1",
  roles: [
    {
      tenant: "acme",
      project: null,
      workspace: null,
      owner: null,
      level: "tenant",
      role: "tenant_admin",
    },
  ],
  spaces: [],
};

const CONNECTION_SPECS: SettingSpecV3[] = [
  {
    key: "connection.base_url",
    section: "connection",
    title: "我的模型地址",
    description: "仅本人使用；留空表示跟随服务端默认模型。",
    scope: "personal",
    kind: "text",
    secret: false,
    choices: [],
    min_value: null,
    max_value: null,
    max_length: 2048,
  },
  {
    key: "connection.api_key",
    section: "connection",
    title: "我的 API Key",
    description: "加密保存，只回显末四位。",
    scope: "personal",
    kind: "text",
    secret: true,
    choices: [],
    min_value: null,
    max_value: null,
    max_length: 512,
  },
];

const ADMIN_SPECS: SettingSpecV3[] = [
  {
    key: "llm.max_calls_per_run",
    section: "llm",
    title: "单次运行调用上限",
    description: "一次运行内允许的模型调用次数。",
    scope: "tenant",
    kind: "int",
    secret: false,
    choices: [],
    min_value: 1,
    max_value: 10000,
    max_length: 512,
  },
  {
    key: "backend.default",
    section: "backend",
    title: "默认执行后端",
    description: "docker 为隔离执行。",
    scope: "tenant",
    kind: "text",
    secret: false,
    choices: ["docker", "local"],
    min_value: null,
    max_value: null,
    max_length: 16,
  },
  {
    key: "tokens.quota_per_user",
    section: "tokens",
    title: "每用户令牌配额",
    description: "同一用户同时有效的本地令牌上限。",
    scope: "tenant",
    kind: "int",
    secret: false,
    choices: [],
    min_value: 1,
    max_value: 1000,
    max_length: 512,
  },
];

const PERSONAL: SettingsListV3 = {
  tenant: "acme",
  scope: "personal",
  writable: true,
  total: 2,
  catalog: CONNECTION_SPECS,
  items: [
    {
      key: "connection.base_url",
      section: "connection",
      is_secret: false,
      value: "https://mine.example/v1",
      hint: "",
      revision: 1,
      updated_at: "2026-11-25T00:00:00Z",
      updated_by: "alice",
    },
    {
      key: "connection.api_key",
      section: "connection",
      is_secret: true,
      value: null,
      hint: "••••1234",
      revision: 2,
      updated_at: "2026-11-25T00:00:00Z",
      updated_by: "alice",
    },
  ],
};

const ADMIN: SettingsListV3 = {
  tenant: "acme",
  scope: "tenant",
  writable: true,
  total: 0,
  catalog: ADMIN_SPECS,
  items: [],
};

const PROVIDERS: ProviderListV3 = {
  tenant: "acme",
  writable: true,
  total: 2,
  items: [
    {
      provider_id: "qwen",
      display_name: "Qwen",
      base_url: "https://api.example.com/v1",
      model: "qwen-max",
      api_key_hint: "••••4321",
      enabled: true,
      is_default: true,
      revision: 1,
      updated_at: "2026-11-25T00:00:00Z",
      updated_by: "alice",
    },
    {
      provider_id: "deepseek",
      display_name: "",
      base_url: "https://api2.example.com/v1",
      model: "deepseek-chat",
      api_key_hint: "",
      enabled: true,
      is_default: false,
      revision: 1,
      updated_at: "2026-11-25T00:00:00Z",
      updated_by: "alice",
    },
  ],
};

interface RecordedWrite {
  method: string;
  path: string;
  body: unknown;
}
function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

const CONNECTIONS: ModelConnections = {
  tenant: "acme", subject: SESSION.subject, enabled: true,
  targets: [{ target_id: "approved", protocol: "openai", models: ["fixture"], model_prefixes: [], discover_models: true }],
  items: [{ connection_id: "a".repeat(32), display_name: "My fixture", target_id: "approved", protocol: "openai", model: "fixture",
    revision: 3, state: "enabled", verified_at: null, secret_present: true, verified: false, is_default: false }],
};

function stubApi(
  options: {
    roles?: SessionV3["roles"];
    connections?: ModelConnections;
    admin?: SettingsListV3;
    providers?: ProviderListV3;
    read?: (path: string) => Response | Promise<Response> | undefined;
  } = {},
) {
  const calls: string[] = [];
  const writes: RecordedWrite[] = [];
  const session = {
    ...SESSION,
    roles: options.roles ?? SESSION.roles,
  };
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const path = String(input);
      const method = (init?.method ?? "GET").toUpperCase();
      calls.push(`${method} ${path}`);
      if (method !== "GET") {
        writes.push({
          method,
          path,
          body: init?.body ? JSON.parse(String(init.body)) : null,
        });
      }
      if (method === "GET" && options.read) {
        const response = await options.read(path);
        if (response) return response;
      }
      if (path === "/api/v3/health") {
        return json({ version: "0.3.0", auth: "oidc", oidc_configured: true });
      }
      if (path === "/api/v3/auth/session") {
        return json(session);
      }
      if (path === "/api/v3/settings/acme/personal") {
        return json(PERSONAL);
      }
      if (path === "/api/v3/settings/acme/model-connections") return json(options.connections ?? CONNECTIONS);
      if (path.startsWith("/api/v3/settings/acme/model-connections/")) {
        if (method === "DELETE") return json({ detail: "revoked" });
        return json(CONNECTIONS.items[0]);
      }
      if (path === "/api/v3/settings/acme/admin") {
        return json(options.admin ?? ADMIN);
      }
      if (path === "/api/v3/settings/acme/providers") {
        return json(options.providers ?? PROVIDERS);
      }
      if (path.includes("/settings/acme/personal/") || path.includes("/settings/acme/admin/")) {
        if (method === "DELETE") {
          return json({ ok: true, detail: "deleted" });
        }
        const key = decodeURIComponent(path.split("/").pop() ?? "");
        return json({
          key,
          section: "connection",
          is_secret: false,
          value: null,
          hint: "",
          revision: 3,
          updated_at: "2026-11-25T00:01:00Z",
          updated_by: "alice",
        });
      }
      if (path.startsWith("/api/v3/settings/acme/providers/")) {
        if (path.endsWith("/default")) {
          return json(PROVIDERS.items[1]);
        }
        if (method === "DELETE") {
          return json({ ok: true, detail: "deleted" });
        }
        const providerId = decodeURIComponent(path.split("/").pop() ?? "");
        return json({ ...PROVIDERS.items[0], provider_id: providerId });
      }
      return json({ code: "NOT_FOUND", message: `unmatched ${path}` }, 404);
    }),
  );
  return { calls, writes };
}

function renderPage() {
  return render(
    <MemoryRouter initialEntries={["/settings"]}>
      <I18nProvider initialLang="en"><SettingsPage /></I18nProvider>
    </MemoryRouter>,
  );
}

async function openProviders() {
  fireEvent.click(await screen.findByRole("button", { name: "Organization Models" }));
  return screen.findByRole("button", { name: "Add provider" });
}

async function openProviderForm() {
  fireEvent.click(await openProviders());
  return screen.findByLabelText("Provider id");
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("SettingsPage", () => {
  it("loads personal connections, never fills the key, and updates only the identified connection", async () => {
    const { calls, writes } = stubApi();
    renderPage();
    fireEvent.click(await screen.findByRole("button", { name: "Edit" }));
    const name = screen.getByLabelText("Display name");
    expect(screen.queryByLabelText("New API key")).toBeNull();
    fireEvent.change(screen.getByLabelText("Credential"), { target: { value: "replace" } });
    expect((screen.getByLabelText("New API key") as HTMLInputElement).value).toBe("");
    fireEvent.change(screen.getByLabelText("Credential"), { target: { value: "keep" } });
    fireEvent.change(name, { target: { value: "Renamed fixture" } });
    fireEvent.submit(name.closest("form")!);
    await waitFor(() => {
      const write = writes.find((item) => item.method === "PATCH");
      expect(write?.path).toBe(`/api/v3/settings/acme/model-connections/${CONNECTIONS.items[0]!.connection_id}`);
      expect(write?.body).toEqual({ display_name: "Renamed fixture", target_id: "approved", model: "fixture", enabled: true, key_action: "keep" });
    });
    expect(calls.some((call) => call.includes("/settings/acme/personal"))).toBe(false);
    expect(await screen.findByText(/Connection saved/)).toBeTruthy();
    await openProviders();
    expect(await screen.findByText("Qwen")).toBeTruthy();
    expect(screen.getAllByText(/••••4321/).length).toBeGreaterThan(0);
  });

  it("hides tenant settings from non-admins and never calls admin endpoints", async () => {
    const { calls } = stubApi({
      roles: [
        {
          tenant: "acme",
          project: null,
          workspace: null,
          owner: null,
          level: "tenant",
          role: "developer",
        },
      ],
    });
    renderPage();

    expect(await screen.findByText(/Tenant administrator role required/)).toBeTruthy();
    expect(await screen.findByText("My fixture")).toBeTruthy();
    expect(calls.some((call) => call.includes("/settings/acme/admin"))).toBe(false);
    expect(calls.some((call) => call.includes("/providers"))).toBe(false);
  });

  it("stays read-only when the server reports writable=false", async () => {
    stubApi({
      connections: { ...CONNECTIONS, enabled: false },
      admin: { ...ADMIN, writable: false },
      providers: { ...PROVIDERS, writable: false },
    });
    renderPage();

    expect(await screen.findByText(/Authentication is disabled/)).toBeTruthy();
    expect(await screen.findByText(/Personal AI connections are disabled/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Model defaults" }));
    const rows = document.querySelectorAll(".setting-row");
    expect(rows.length).toBeGreaterThan(0);
    for (const row of Array.from(rows)) {
      const buttons = row.querySelectorAll("button");
      expect(buttons.length).toBeGreaterThan(0);
      for (const button of Array.from(buttons)) {
        expect((button as HTMLButtonElement).disabled).toBe(true);
      }
    }
    const addProvider = await openProviders() as HTMLButtonElement;
    expect(addProvider.disabled).toBe(true);
  });

  it("omits the stored key when the provider form leaves it empty", async () => {
    const { writes } = stubApi();
    renderPage();

    const idInput = await openProviderForm() as HTMLInputElement;
    fireEvent.change(idInput, { target: { value: "Qwen2" } });
    fireEvent.change(screen.getByLabelText("Base URL"), {
      target: { value: "https://api3.example.com/v1" },
    });
    fireEvent.change(screen.getByLabelText("Model"), { target: { value: "qwen-plus" } });
    fireEvent.submit(idInput.closest("form")!);

    await waitFor(() => {
      const write = writes.find((item) => item.method === "PUT");
      expect(write).toBeTruthy();
      expect(write!.path).toBe("/api/v3/settings/acme/providers/qwen2");
      const body = write!.body as Record<string, unknown>;
      expect(body["api_key"]).toBeUndefined();
      expect(body["base_url"]).toBe("https://api3.example.com/v1");
      expect(body["enabled"]).toBe(true);
    });

    const defaults = screen.getAllByRole("button", { name: "Set default" });
    fireEvent.click(defaults[1]!);
    await waitFor(() => {
      expect(
        writes.some(
          (item) =>
            item.method === "POST" &&
            item.path === "/api/v3/settings/acme/providers/deepseek/default",
        ),
      ).toBe(true);
    });
  });

  it("asks for confirmation before destructive writes", async () => {
    const { writes } = stubApi();
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    renderPage();

    await openProviders();
    const deleteButton = (await screen.findAllByRole("button", { name: "Delete" }))[0]!;
    fireEvent.click(deleteButton);
    expect(confirm).toHaveBeenCalledTimes(1);
    expect(writes.some((item) => item.method === "DELETE")).toBe(false);

    fireEvent.click(screen.getByRole("button", { name: "My AI Connections" }));
    const deleteConnection = await screen.findByRole("button", { name: "Delete" });
    fireEvent.click(deleteConnection);
    expect(confirm).toHaveBeenCalledTimes(2);
    expect(writes.some((item) => item.method === "DELETE")).toBe(false);

    confirm.mockReturnValue(true);
    fireEvent.click(deleteConnection);
    await waitFor(() => {
      expect(
        writes.some(
          (item) =>
            item.method === "DELETE" &&
            item.path === `/api/v3/settings/acme/model-connections/${CONNECTIONS.items[0]!.connection_id}`,
        ),
      ).toBe(true);
    });
    confirm.mockRestore();
  });

  it("explains the frozen Debug model and shows provider revisions without claiming availability", async () => {
    stubApi({ providers: { ...PROVIDERS, items: [{ ...PROVIDERS.items[0]!, revision: 17 }] } });
    renderPage();
    await screen.findByRole("heading", { name: "AI Models" });
    fireEvent.click(await screen.findByRole("button", { name: "Model defaults" }));
    expect(await screen.findByText(/Debug freezes the initiating account/)).toBeTruthy();
    expect(screen.getByText(/Configuration drift blocks resume/)).toBeTruthy();
    expect(screen.getByText(/Replay does not contact a live model/)).toBeTruthy();
    await openProviders();
    const provider = await screen.findByText("Qwen");
    expect(within(provider.closest("table")!).getByRole("columnheader", { name: "Revision" })).toBeTruthy();
    expect(within(provider.closest("tr")!).getByRole("cell", { name: "17" })).toBeTruthy();
  });

  it.each(["tenant", "subject"] as const)("rejects a personal connection list with a mismatched %s", async (field) => {
    stubApi({ connections: { ...CONNECTIONS, [field]: "wrong" } });
    renderPage();
    await screen.findByText(/Personal connections are unavailable/);
    expect(screen.queryByText("My fixture")).toBeNull();
  });

  it.each(["admin", "providers"] as const)("rejects a tenant settings response with mismatched %s", async (kind) => {
    stubApi({ [kind]: { ...(kind === "admin" ? ADMIN : PROVIDERS), tenant: "wrong" } });
    renderPage();
    fireEvent.click(await screen.findByRole("button", { name: "Organization Models" }));
    await screen.findByText("Tenant settings identity mismatch.");
    expect(screen.queryByLabelText("Provider id")).toBeNull();
  });

  it("removes loaded settings and provider secrets after read permission is revoked", async () => {
    let denied = false;
    const { writes } = stubApi({ read: (path) => denied && path.startsWith("/api/v3/settings/")
      ? json({ code: "FORBIDDEN", message: "revoked" }, 403) : undefined });
    renderPage();
    await openProviders();
    await waitFor(() => expect((screen.getByRole("button", { name: "Refresh" }) as HTMLButtonElement).disabled).toBe(false));
    denied = true;
    fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
    await waitFor(() => expect(screen.queryByText("Qwen")).toBeNull());
    fireEvent.click(screen.getByRole("button", { name: "My AI Connections" }));
    await screen.findByText(/Personal connections are unavailable/);
    expect(screen.queryByLabelText("New API key")).toBeNull();
    expect(screen.queryByText(/••••4321/)).toBeNull();
    expect(screen.queryByText("Qwen")).toBeNull();
    expect(writes).toEqual([]);
  });

  it("clears tenant-bound inputs while loading a new tenant and never sends the old values there", async () => {
    let release!: () => void;
    const gate = new Promise<void>((resolve) => { release = resolve; });
    const { writes, calls } = stubApi({ roles: [...SESSION.roles, { ...SESSION.roles[0]!, tenant: "beta" }],
      read: (path) => {
        if (!path.startsWith("/api/v3/settings/beta/")) return undefined;
        return gate.then(() => {
          if (path.endsWith("/model-connections")) return json({ ...CONNECTIONS, tenant: "beta", items: [
            { ...CONNECTIONS.items[0]!, display_name: "Beta fixture" },
          ] });
          if (path.endsWith("/admin")) return json({ ...ADMIN, tenant: "beta" });
          if (path.endsWith("/providers")) return json({ ...PROVIDERS, tenant: "beta", items: [] });
          throw new Error(`Unexpected beta request: ${path}`);
        });
      } });
    renderPage();
    fireEvent.click(await screen.findByRole("button", { name: "Edit" }));
    fireEvent.change(screen.getByLabelText("Credential"), { target: { value: "replace" } });
    const oldKey = screen.getByLabelText("New API key");
    fireEvent.change(oldKey, { target: { value: "unsaved-fixture" } });
    fireEvent.change(screen.getByLabelText("Tenant"), { target: { value: "beta" } });
    await waitFor(() => expect(calls).toContain("GET /api/v3/settings/beta/model-connections"));
    expect(screen.queryByLabelText("New API key")).toBeNull();
    expect(screen.queryByLabelText("Provider id")).toBeNull();
    expect(screen.queryByText("Qwen")).toBeNull();
    expect(writes).toEqual([]);
    await act(async () => { release(); });
    expect(await screen.findByText("Beta fixture")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Tenant"), { target: { value: "acme" } });
    expect(await screen.findByText("My fixture")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    fireEvent.change(screen.getByLabelText("Credential"), { target: { value: "replace" } });
    expect((screen.getByLabelText("New API key") as HTMLInputElement).value).toBe("");
    expect(writes).toEqual([]);
  });

  it("uses only v3 settings APIs and does not expose retired token panels", async () => {
    const { calls } = stubApi();
    renderPage();

    expect(await screen.findByText("My fixture")).toBeTruthy();
    expect(calls.every((call) => call.includes("/api/v3/"))).toBe(true);
    expect(calls.some((call) => call.includes("/v2/capabilities"))).toBe(false);
    expect(screen.queryByRole("heading", { name: "Execution targets" })).toBeNull();
    expect(screen.queryByLabelText("API token")).toBeNull();
    expect(screen.queryByLabelText("API base URL")).toBeNull();
  });
});
