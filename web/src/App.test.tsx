/** 产品路由：Projects 为入口，旧控制台不加载 v2 页面，也不再请求 v2 health。 */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { App } from "./App";
import { I18nProvider } from "./i18n/I18nContext";

const SESSION = {
  subject: "user:fixture",
  kind: "user",
  display_name: "Fixture User",
  issuer: "local",
  via: "local",
  expires_at: null,
  csrf_token: "fixture-csrf",
  roles: [],
  spaces: [],
};

const HEALTH = {
  version: "0.3.0",
  mode: "enterprise",
  auth: "local_token",
  oidc_configured: false,
  local_login_available: true,
   storage_backend: "mysql",
  session_ttl_s: 28800,
  private_break_glass: false,
  legacy_api: true,
};

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

function pathOf(url: string): string {
  return url.replace(/^https?:\/\/[^/]+/, "") || "/";
}

function stubFetch(options: { session?: () => Response; health?: () => Response } = {}) {
  const fetchImpl = vi.fn<typeof fetch>(async (input) => {
    const path = pathOf(String(input));
    if (path === "/api/v3/auth/session") return options.session?.() ?? json(SESSION);
    if (path === "/api/v3/health") return options.health?.() ?? json(HEALTH);
    return json({ error: { code: "NOT_FOUND", message: "not found" } }, 404);
  });
  vi.stubGlobal("fetch", fetchImpl);
  return fetchImpl;
}

function renderAt(path: string) {
  window.history.replaceState({}, "", path);
  return render(
    <I18nProvider initialLang="en">
      <App />
    </I18nProvider>
  );
}

beforeEach(() => { window.localStorage.clear(); document.documentElement.removeAttribute("data-theme"); });

afterEach(() => {
  window.history.replaceState({}, "", "/");
  vi.unstubAllGlobals();
  document.documentElement.removeAttribute("data-theme");
});

it.each(["/", "/workspaces"])("redirects %s to the Projects entry", async (path) => {
  const fetchImpl = stubFetch();
  renderAt(path);

  expect(await screen.findByRole("heading", { name: "Projects" })).toBeTruthy();
  expect(window.location.pathname).toBe("/projects");
  expect(fetchImpl.mock.calls.some(([url]) => pathOf(String(url)).startsWith("/v2/"))).toBe(false);
});

it.each(["/canvas", "/canvas/legacy", "/runs/new", "/artifacts"])(
  "shows a migration notice without loading the legacy page at %s",
  async (path) => {
    const fetchImpl = stubFetch();
    renderAt(path);

    expect(await screen.findByRole("heading", { name: "This page has a new home" })).toBeTruthy();
    expect(window.location.pathname).toBe(path);
    expect(fetchImpl.mock.calls.some(([url]) => pathOf(String(url)).startsWith("/v2/"))).toBe(false);
  },
);

it("renders the login page outside the product session shell", async () => {
  const fetchImpl = stubFetch();
  renderAt("/login");

  expect(await screen.findByRole("heading", { name: "ChipDesign" })).toBeTruthy();
  expect(screen.getByLabelText("Username")).toBeTruthy();
  expect(fetchImpl.mock.calls.some(([url]) => pathOf(String(url)) === "/api/v3/auth/session")).toBe(false);
});

it.each([
  ["/settings/profiles", "Simulator profiles"],
  ["/settings/providers", "Remote EDA Providers"],
  ["/settings/access", "Members"],
  ["/settings/model", "AI Models"],
] as const)("renders the dedicated settings route %s", async (path, heading) => {
  const fetchImpl = stubFetch(path === "/settings/profiles" ? {
    session: () => json({ ...SESSION, spaces: [{ tenant: "acme", project: "chip", workspace: "core",
      tenant_name: "Acme", project_name: "Chip", workspace_name: "Core", owner: null, visibility: "shared", role: "viewer" }] }),
  } : {});
  renderAt(path);
  expect(await screen.findByRole("heading", { name: heading })).toBeTruthy();
  const navigation = {
    "/settings/profiles": "Verification settings",
    "/settings/providers": "Provider views",
    "/settings/access": "Settings sections",
    "/settings/model": "AI model settings",
  }[path];
  expect(await screen.findByRole("navigation", { name: navigation })).toBeTruthy();
  expect(window.location.pathname).toBe(path === '/settings/access' ? '/settings/workspace/members' : path);
  expect(fetchImpl.mock.calls.some(([url]) => pathOf(String(url)).startsWith("/v2/"))).toBe(false);
});

it("renders general preferences at the single settings entry and persists language and theme", async () => {
  stubFetch();
  renderAt("/settings");
  expect(await screen.findByRole("heading", { name: "General" })).toBeTruthy();
  expect(window.location.pathname).toBe("/settings");
  const nav = screen.getByRole("navigation", { name: "Settings sections" });
  for (const name of ["AI Models", "Security", "My access", "Simulators", "EDA Tools", "Login / SSO", "Members", "Service tokens", "Planning & tasks"]) {
    expect(within(nav).getByRole("link", { name })).toBeTruthy();
  }
  expect(within(nav).queryByRole("link", { name: "Users" })).toBeNull();
  expect(within(nav).queryByRole("link", { name: "Audit log" })).toBeNull();
  fireEvent.change(screen.getByRole("combobox", { name: "Theme" }), { target: { value: "dark" } });
  expect(document.documentElement.dataset.theme).toBe("dark");
  expect(window.localStorage.getItem("cda.theme")).toBe("dark");
  fireEvent.change(screen.getByRole("combobox", { name: "Theme" }), { target: { value: "system" } });
  expect(document.documentElement.hasAttribute("data-theme")).toBe(false);
  fireEvent.change(screen.getByRole("combobox", { name: "Language" }), { target: { value: "zh" } });
  expect(screen.getByRole("heading", { name: "通用" })).toBeTruthy();
  expect(window.localStorage.getItem("cda.i18n.lang")).toBe("zh");
  fireEvent.change(screen.getByRole("combobox", { name: "语言" }), { target: { value: "en" } });
  expect(screen.getByRole("heading", { name: "General" })).toBeTruthy();
});

it("keeps the account in the sidebar footer and planning connected to the existing drawer", async () => {
  stubFetch();
  renderAt("/settings/planning");
  expect(await screen.findByRole("heading", { name: "Planning & tasks" })).toBeTruthy();
  expect(document.querySelector(".sidebar-foot .user-menu-name")?.textContent).toBe("Fixture User");
  expect(document.querySelector(".product-topbar .user-menu")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Task overview" }));
  expect(await screen.findByRole("region", { name: "Task overview" })).toBeTruthy();
  expect(screen.getByRole("button", { name: "Task overview" }).getAttribute("aria-expanded")).toBe("true");
  fireEvent.keyDown(window, { key: "Escape" });
  await waitFor(() => expect(screen.queryByRole("region", { name: "Task overview" })).toBeNull());
});

it("shows administrator settings only for the matching session grants", async () => {
  stubFetch({ session: () => json({ ...SESSION, instance_admin: true }) });
  renderAt("/settings");
  const nav = await screen.findByRole("navigation", { name: "Settings sections" });
  expect(within(nav).getByRole("link", { name: "Users" })).toBeTruthy();
  expect(within(nav).getByRole("link", { name: "Audit log" })).toBeTruthy();
  expect(within(nav).queryByRole("link", { name: "History import" })).toBeNull();
});

it("keeps settings navigation query and fragment context and avoids duplicate access navigation", async () => {
  stubFetch();
  renderAt("/settings/account/security?space=acme%2Fchip%2Fcore#session");
  const nav = await screen.findByRole("navigation", { name: "Settings sections" });
  expect(within(nav).getByRole("link", { name: "Members" }).getAttribute("href")).toBe("/settings/workspace/members?space=acme%2Fchip%2Fcore#session");
  expect(screen.queryByRole("navigation", { name: "Settings" })).toBeNull();
});

it("redirects model-account to the existing model page and preserves tenant and fragment", async () => {
  stubFetch();
  renderAt("/settings/model-account?tenant=acme#providers");
  await screen.findByRole("heading", { name: "AI Models" });
  expect(window.location.pathname).toBe("/settings/model");
  expect(window.location.search).toBe("?tenant=acme");
  expect(window.location.hash).toBe("#providers");
});

it("redirects the retired enterprise entry to workspace access", async () => {
  stubFetch();
  renderAt("/enterprise?space=acme%2Fchip%2Fcore");
  expect(await screen.findByRole("heading", { name: "Members" })).toBeTruthy();
  expect(window.location.pathname).toBe("/settings/workspace/members");
  expect(window.location.search).toBe('?space=acme%2Fchip%2Fcore');
});

it("shows a service failure instead of an empty product when v3 is unavailable", async () => {
  stubFetch({ session: () => json({ code: "UNAVAILABLE", message: "offline" }, 503) });
  renderAt("/projects");

  expect(await screen.findByRole("heading", { name: "Workspace service unavailable" })).toBeTruthy();
  expect(screen.getByRole("button", { name: "Retry" })).toBeTruthy();
});

it("redirects an unauthenticated product request to the safe login return route", async () => {
  stubFetch({ session: () => json({ code: "UNAUTHENTICATED", message: "sign in" }, 401) });
  renderAt("/projects");

  await waitFor(() => expect(window.location.pathname).toBe("/login"));
  expect(window.location.search).toContain("return_to=%2Fprojects");
});
