import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { createEnterpriseClient, type RegistryEntryViewV3, type SessionV3 } from "../api/enterprise";
import { ProductSessionContext, type ProductSessionContextValue } from "../components/ProductSessionContext";
import { RemoteProvidersPage } from "./RemoteProvidersPage";
import { SimulatorProfilesPage } from "./SimulatorProfilesPage";

const SESSION: SessionV3 = {
  subject: "alice", kind: "user", display_name: "Alice", issuer: "local", via: "session", expires_at: null, csrf_token: "csrf",
  roles: [{ tenant: "acme", project: "chip", workspace: null, owner: null, level: "project", role: "project_admin" }],
  spaces: [{ tenant: "acme", tenant_name: "Acme", project: "chip", project_name: "Chip", workspace: "core", workspace_name: "Core", owner: null, visibility: "shared", role: "developer" }],
};

const ENTRY: RegistryEntryViewV3 = {
  entry_id: "remote-sim", kind: "tool", source_kind: "commercial", ecosystem: "generic", transport: "http", tenant: "acme", project: "chip",
  display_name: "Remote Simulator", description: "fixture", priority: 100, status: "enabled", current_revision: 3,
  revision: {
    revision: 3, adapter: "cocotb", parser: "results-xml", adapter_approved: true, schema_digest: null, command_name: null, image_digest: null,
    endpoint_ref: "https://eda.example/invoke", has_secret: true,
    capabilities: [{ stage: "sim", native_report: "results.xml", equivalence_class: "sim-results-xml", signoff: false, formal_tasks: [] }], params: [], note: "pinned", created_by: "alice", created_at: "2026-11-23T00:00:00Z",
  },
  health: { state: "degraded", effective_state: "unknown", detail: "TTL elapsed", source: "server-probe", checked_at: "2026-11-23T00:00:00Z", expires_at: "2026-11-23T00:01:00Z", expired: true },
  created_by: "alice", created_at: "2026-11-23T00:00:00Z", updated_at: "2026-11-23T00:00:00Z",
};

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
}

interface StubOptions {
  role?: "viewer" | "project_admin";
  auth?: "oidc" | "none";
  profilesStatus?: number;
  registryStatus?: number;
  eda?: "passed" | "failed" | "scripted";
}

function stubApi(options: StubOptions = {}) {
  const calls: { method: string; path: string; body: unknown }[] = [];
  const roles = SESSION.roles.map((role) => ({ ...role, role: options.role ?? role.role }));
  const session: SessionV3 = { ...SESSION, roles, spaces: SESSION.spaces.map((space) => ({ ...space, role: options.role ?? space.role })) };
  const versionId = "a".repeat(32);
  const summary = { schema: 1, provider_id: "remote-sim", provider_version_id: versionId, version: 1,
    status: "pending", vendor: "vcs", protocol: "http", endpoint_id: "eda", granted_stages: [] };
  const spec = { schema: 1, vendor: "vcs", protocol: "http", adapter_version: "v1", endpoint_id: "eda",
    endpoint: "https://eda.example:443/invoke", secret_ref: "eda-token", notes: "", timeouts: {
      connect_s: 5, discover_s: 10, submit_s: 30, query_s: 15, cancel_s: 15, collect_s: 60, poll_interval_s: 5,
    } };
  let connection: unknown = null;
  let status = "pending";
  const fetchImpl = vi.fn<typeof fetch>(async (input, init) => {
    const url = new URL(String(input), "https://ui.example");
    const method = init?.method ?? "GET";
    calls.push({ method, path: `${url.pathname}${url.search}`, body: init?.body ? JSON.parse(String(init.body)) : null });
    if (url.pathname === "/api/v3/health") return json({ version: "0.3", auth: options.auth ?? "oidc", oidc_configured: true });
    if (url.pathname === "/api/v3/auth/session") return json(session);
    if (url.pathname === "/api/v3/workspaces/acme/chip/core/compute-environments") return json([{
      name: "Linux compute", environment_id: "pool1", version: 3, via_ssh: true, scheduler: "slurm",
      stages: ["lint", "synthesis"], wall_minutes: 120, desktop: "ETX", desktop_url: "https://etx.example/",
      queue: "eda", cpus: 2, memory_mib: 4096, tools: ["yosys 0.50"], runtime: "docker", status: "active",
    }]);
    if (url.pathname === "/api/v3/workspaces/acme/chip/core/task-resources") return json({ hosts: [], live_worker_sessions: 1 });
    const edaRoot = "/api/v3/workspaces/acme/chip/core/eda-providers";
    if (options.eda && url.pathname.startsWith(edaRoot)) {
      const detail = () => ({ ...summary, status, spec, connection, tools: [], approved_adapters: [],
        facts: { registered: true, probe_passed: false, license_available: false, simulation_passed: false } });
      if (url.pathname === edaRoot) return json(method === "GET" ? { items: [summary], truncated: false } : detail());
      if (url.pathname.endsWith("/approvals")) { status = "active"; return json(detail()); }
      if (url.pathname.endsWith("/status")) { status = JSON.parse(String(init?.body)).status; return json(detail()); }
      if (url.pathname.endsWith("/connection-tests") && method === "POST") {
        expect(new Headers(init?.headers).get("Idempotency-Key")).toBeTruthy();
        expect(new Headers(init?.headers).get("X-CSRF-Token")).toBe("csrf");
        connection = { probe_id: "b".repeat(32), state: "running", findings: null };
        return json(connection, 202);
      }
      if (url.pathname.includes("/connection-tests/")) {
        const failed = options.eda === "failed";
        connection = { probe_id: "b".repeat(32), state: failed ? "failed" : "passed", findings: {
          reachable: true, protocol_ok: true, auth_ok: !failed, license: failed ? "unavailable" : "available",
          observed_vendor: "vcs", transport: options.eda === "scripted" ? "scripted" : "http", ran_simulation: false,
          tools: failed ? [] : [{ name: "vcs", version: "test-version", stages: ["simulation"], native_report: "results.xml" }],
          failure: failed ? "license_unavailable" : null, detail: "测试夹具，不是真实工具验收",
        } };
        return json(connection);
      }
      return json(detail());
    }
    if (url.pathname === "/api/v3/workspaces/acme/chip/core/simulator-profiles") {
      return json({ schema: 1, items: [], has_more: false, next_cursor: null });
    }
    if (url.pathname === "/api/v3/workspaces/acme/chip/core/simulator-catalogue") {
      return json({ schema: 1, items: [] });
    }
    if (url.pathname === "/api/v3/workspaces/acme/chip/core/workflow-profiles") {
      if (options.profilesStatus) return json({ code: "NOT_FOUND", message: "not enabled" }, options.profilesStatus);
      return json({ items: [{ workflow_id: "fifo-sim", version: 2, stages: [{ stage_id: "sim", kind: "simulation" }], edges: [] }], default_resources: { cpus: 2, memory_mib: 2048, timeout_s: 60 } });
    }
    if (url.pathname === "/api/v3/registry/entries") {
      if (options.registryStatus) return json({ code: "FORBIDDEN", message: "not allowed" }, options.registryStatus);
      return json({ items: [ENTRY], total: 1 });
    }
    if (url.pathname === "/api/v3/registry/entries/remote-sim/status") return json({ ...ENTRY, status: JSON.parse(String(init?.body)).status });
    if (url.pathname === "/api/v3/registry/entries/remote-sim/revisions") return json({ ...ENTRY, current_revision: 4, revision: { ...ENTRY.revision, revision: 4 } }, 201);
    if (url.pathname === "/api/v3/registry/entries" && method === "POST") return json({ ...ENTRY, entry_id: "new-provider" }, 201);
    return json({ code: "NOT_FOUND", message: `unmatched ${url.pathname}` }, 404);
  });
  vi.stubGlobal("fetch", fetchImpl);
  const client = createEnterpriseClient({ fetchImpl });
  const value: ProductSessionContextValue = {
    client, scope: null,
    session: { data: session, error: null, loading: false, refresh: vi.fn(), needsLogin: false, spaces: session.spaces, login: vi.fn(), signOut: vi.fn(async () => {}) },
  };
  return { calls, value };
}

function renderPage(node: React.ReactNode, value: ProductSessionContextValue) {
  return render(<MemoryRouter><ProductSessionContext.Provider value={value}>{node}</ProductSessionContext.Provider></MemoryRouter>);
}

afterEach(() => vi.unstubAllGlobals());

describe("Simulator Profiles", () => {
  it("separates workflow profiles from simulator configuration and links to EDA tools", async () => {
    const { value, calls } = stubApi();
    renderPage(<SimulatorProfilesPage />, value);
    expect(screen.getByRole("link", { name: "EDA tools" }).getAttribute("href")).toBe("/settings/providers");
    expect(screen.getByRole("button", { name: "Supported Simulators" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Workflows" }));
    expect(screen.getByRole("heading", { name: "Verification workflows" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Supported Simulators" })).toBeNull();
    expect(await screen.findByText("fifo-sim")).toBeTruthy();
    expect(calls.some((call) => call.path === "/api/v3/workspaces/acme/chip/core/workflow-profiles")).toBe(true);
    expect(calls.some((call) => call.path.startsWith("/api/v3/registry/entries?"))).toBe(false);
    expect(calls.some((call) => call.path === "/api/v3/workspaces/acme/chip/core/simulator-catalogue?include_experimental=true")).toBe(true);
    expect(screen.queryByRole("button", { name: "New Profile" })).toBeNull();
  });

  it("shows unavailable workflows without hiding the tools link or falling back", async () => {
    const { value } = stubApi({ profilesStatus: 404 });
    renderPage(<SimulatorProfilesPage />, value);
    fireEvent.click(screen.getByRole("button", { name: "Workflows" }));
    expect(await screen.findByRole("heading", { name: "Verification workflows is not available" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "EDA tools" }).getAttribute("href")).toBe("/settings/providers");
    const section = screen.getByRole("heading", { name: "Verification workflows" }).closest("section") as HTMLElement;
    expect(within(section).getByText(/No legacy fallback was used/)).toBeTruthy();
  });
});

describe("Remote EDA Providers", () => {
  it("keeps compute configuration separate from live allocations and refreshes by workspace", async () => {
    const { value, calls } = stubApi();
    await value.client.session();
    renderPage(<RemoteProvidersPage />, value);
    expect(calls.some(c => c.path.endsWith("/compute-environments"))).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "Environments" }));
    await screen.findByText("Configured");
    expect(screen.getByText(/SSH → slurm/)).toBeTruthy();
    expect(screen.getByRole("link", { name: /ETX/ }).getAttribute("href")).toBe("https://etx.example/");
    expect(screen.getByText("No active leases.")).toBeTruthy();
    expect(screen.getByText("Live worker sessions · 1")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
    await waitFor(() => expect(calls.filter(c => c.path.endsWith("/compute-environments"))).toHaveLength(2));
  });
  it("连接测试经 202、轮询终态后批准固定版本，停用走状态 CAS", async () => {
    const { value, calls } = stubApi({ eda: "passed" });
    await value.client.session();
    renderPage(<RemoteProvidersPage />, value);
    fireEvent.click(screen.getByRole("button", { name: "Execution" }));
    fireEvent.click(await screen.findByRole("button", { name: "remote-sim · v1" }));
    const test = await screen.findByRole("button", { name: "Test Connection" });
    fireEvent.click(test);
    await screen.findByText(/连接探测：running/);
    expect((screen.getByRole("button", { name: "批准探测能力" }) as HTMLButtonElement).disabled).toBe(true);
    await screen.findByText(/连接探测：passed/, {}, { timeout: 3000 });
    await waitFor(() => expect((screen.getByRole("button", { name: "批准探测能力" }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByRole("button", { name: "批准探测能力" }));
    await screen.findByRole("heading", { name: "remote-sim v1 · active" });
    expect(calls.find((call) => call.path.endsWith("/approvals"))?.body).toEqual({
      schema: 1, provider_version_id: "a".repeat(32), probe_id: "b".repeat(32),
    });
    fireEvent.click(screen.getByRole("button", { name: "停用执行 Provider" }));
    await screen.findByRole("heading", { name: "remote-sim v1 · disabled" });
    expect(calls.find((call) => call.path.includes("eda-providers/") && call.path.endsWith("/status"))?.body)
      .toMatchObject({ expected_status: "active", status: "disabled" });
    expect(screen.getByText(/仿真：未由连接探测执行/)).toBeTruthy();
  });

  it.each(["failed", "scripted"] as const)("%s 探测不得批准或冒充仿真通过", async (eda) => {
    const { value, calls } = stubApi({ eda });
    await value.client.session();
    renderPage(<RemoteProvidersPage />, value);
    fireEvent.click(screen.getByRole("button", { name: "Execution" }));
    fireEvent.click(await screen.findByRole("button", { name: "remote-sim · v1" }));
    fireEvent.click(await screen.findByRole("button", { name: "Test Connection" }));
    await screen.findByText(/通道 (http|scripted)/, {}, { timeout: 3000 });
    expect((screen.getByRole("button", { name: "批准探测能力" }) as HTMLButtonElement).disabled).toBe(true);
    if (eda === "failed") expect(screen.getByText(/Environment Unavailable · license_unavailable/)).toBeTruthy();
    expect(calls.some((call) => call.path.endsWith("/approvals"))).toBe(false);
  });

  it("执行配置只登记新版本，并保留独立的 Registry 管理", async () => {
    const { value, calls } = stubApi({ eda: "passed" });
    await value.client.session();
    renderPage(<RemoteProvidersPage />, value);
    fireEvent.click(screen.getByRole("button", { name: "Execution" }));
    fireEvent.click(await screen.findByRole("button", { name: "remote-sim · v1" }));
    fireEvent.click(await screen.findByRole("button", { name: "复制为新配置版本" }));
    fireEvent.change(screen.getByLabelText("配置说明"), { target: { value: "新配置" } });
    fireEvent.click(screen.getByRole("button", { name: "保存执行配置" }));
    await waitFor(() => expect(calls.some((call) => call.method === "POST" && call.path.endsWith("/eda-providers"))).toBe(true));
    expect(calls.find((call) => call.method === "POST" && call.path.endsWith("/eda-providers"))?.body)
      .toMatchObject({ provider_id: "remote-sim", spec: { notes: "新配置", secret_ref: "eda-token" } });
    expect(calls.some((call) => call.path.includes("/connection-tests"))).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "Registry" }));
    expect(screen.getByRole("button", { name: "Register provider" })).toBeTruthy();
  });

  it.each([{ role: "viewer" as const }, { auth: "none" as const }])("无管理权限时执行 Provider 只读 %o", async (options) => {
    const { value, calls } = stubApi({ eda: "passed", ...options });
    renderPage(<RemoteProvidersPage />, value);
    fireEvent.click(screen.getByRole("button", { name: "Execution" }));
    fireEvent.click(await screen.findByRole("button", { name: "remote-sim · v1" }));
    const test = await screen.findByRole("button", { name: "Test Connection" });
    expect((test as HTMLButtonElement).disabled).toBe(true);
    expect(screen.queryByRole("button", { name: "保存执行配置" })).toBeNull();
    expect(calls.every((call) => call.method === "GET")).toBe(true);
  });

  it("shows server-reported health, expiry, source and secret presence without secret values", async () => {
    const { value } = stubApi();
    renderPage(<RemoteProvidersPage />, value);
    const table = await screen.findByRole("table");
    expect(within(table).getByText(/unknown · expired/)).toBeTruthy();
    fireEvent.click(within(table).getByRole("button", { name: /Remote Simulator/ }));
    expect(screen.getByText(/server-probe/)).toBeTruthy();
    expect(screen.getByText(/2026-11-23T00:01:00Z/)).toBeTruthy();
    expect(screen.getByText("Secret reference").nextElementSibling?.textContent).toBe("Configured");
    expect(document.body.textContent).not.toContain("secret-ref-value");
    expect(screen.queryByRole("button", { name: "Test Connection unavailable" })).toBeNull();
    expect(screen.getByText(/a probe never counts as simulation PASS/)).toBeTruthy();
  });

  it("uses browser-compatible identifier patterns and rejects invalid values natively", async () => {
    const { value } = stubApi();
    renderPage(<RemoteProvidersPage />, value);
    fireEvent.click(await screen.findByRole("button", { name: /Remote Simulator/ }));
    fireEvent.click(screen.getByRole("button", { name: "Register provider" }));
    for (const name of ["Entry id", "New parser", "New equivalence class", "Revision parser", "Revision equivalence class"]) {
      if (name === "Revision parser") fireEvent.click(screen.getByRole("button", { name: "New revision" }));
      const input = screen.getByLabelText(name) as HTMLInputElement;
      expect(() => new RegExp(input.pattern, "v")).not.toThrow();
      fireEvent.change(input, { target: { value: "bad value" } });
      expect(input.checkValidity()).toBe(false);
      fireEvent.change(input, { target: { value: "valid-name_1" } });
      expect(input.checkValidity()).toBe(true);
    }
  });

  it("keeps Registry management read-only for viewers", async () => {
    const { value, calls } = stubApi({ role: "viewer" });
    renderPage(<RemoteProvidersPage />, value);
    expect(await screen.findByText(/can read Registry entries but cannot create/)).toBeTruthy();
    fireEvent.click(await screen.findByRole("button", { name: /Remote Simulator/ }));
    for (const name of ["Enable", "Disable", "Tombstone", "New revision"]) expect(screen.queryByRole("button", { name })).toBeNull();
    expect(screen.queryByRole("button", { name: "Register provider" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Append revision" })).toBeNull();
    expect(calls.every((call) => call.method === "GET")).toBe(true);
  });

  it("disables writes when authentication is disabled even for an administrator", async () => {
    const { value, calls } = stubApi({ auth: "none" });
    renderPage(<RemoteProvidersPage />, value);
    expect(await screen.findByText(/Authentication is disabled; Registry writes are unavailable/)).toBeTruthy();
    expect(calls.every((call) => call.method === "GET")).toBe(true);
  });

  it("creates an entry, appends an immutable revision and changes status through v3 APIs", async () => {
    const { value, calls } = stubApi();
    renderPage(<RemoteProvidersPage />, value);
    fireEvent.click(await screen.findByRole("button", { name: /Remote Simulator/ }));
    fireEvent.click(screen.getByRole("button", { name: "Register provider" }));
    fireEvent.change(screen.getByLabelText("Entry id"), { target: { value: "new-provider" } });
    fireEvent.change(screen.getByLabelText("Display name"), { target: { value: "New Provider" } });
    fireEvent.change(screen.getByLabelText("New endpoint reference"), { target: { value: "https://eda.example/new" } });
    const form = screen.getByLabelText("Entry id").closest("form")!;
    fireEvent.click(within(form).getByRole("button", { name: "Register provider" }));
    await waitFor(() => expect(calls.some((call) => call.method === "POST" && call.path === "/api/v3/registry/entries")).toBe(true));
    const create = calls.find((call) => call.method === "POST" && call.path === "/api/v3/registry/entries")!;
    expect(create.body).toMatchObject({ tenant: "acme", project: "chip", entry_id: "new-provider", revision: { endpoint_ref: "https://eda.example/new", capabilities: [{ stage: "lint" }] } });

    fireEvent.click(await screen.findByRole("button", { name: "New revision" }));
    fireEvent.change(screen.getByLabelText("Revision note"), { target: { value: "new endpoint" } });
    fireEvent.click(screen.getByRole("button", { name: "Append revision" }));
    await waitFor(() => expect(calls.some((call) => call.path === "/api/v3/registry/entries/remote-sim/revisions")).toBe(true));
    const append = calls.find((call) => call.path === "/api/v3/registry/entries/remote-sim/revisions")!;
    expect(append.method).toBe("POST");
    expect(append.body).toMatchObject({ tenant: "acme", revision: { note: "new endpoint" } });
    expect((append.body as { revision: { secret_ref: string | null } }).revision.secret_ref).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Disable" }));
    await waitFor(() => expect(calls.some((call) => call.path === "/api/v3/registry/entries/remote-sim/status" && (call.body as { status: string }).status === "disabled")).toBe(true));
  });

  it("shows forbidden registry access as an error, not an empty success", async () => {
    const { value } = stubApi({ registryStatus: 403 });
    renderPage(<RemoteProvidersPage />, value);
    expect(await screen.findByText(/You do not have permission/)).toBeTruthy();
    expect(screen.queryByText(/No Registry entries were returned/)).toBeNull();
  });
});
