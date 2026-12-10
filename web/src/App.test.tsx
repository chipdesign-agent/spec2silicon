/** 产品路由：Projects 为入口，旧控制台不加载 v2 页面，也不再请求 v2 health。 */
import { render, screen, waitFor } from "@testing-library/react";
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

beforeEach(() => window.localStorage.clear());

afterEach(() => {
  window.history.replaceState({}, "", "/");
  vi.unstubAllGlobals();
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

  expect(await screen.findByRole("heading", { name: "Welcome back" })).toBeTruthy();
  expect(screen.getByLabelText("Username")).toBeTruthy();
  expect(fetchImpl.mock.calls.some(([url]) => pathOf(String(url)) === "/api/v3/auth/session")).toBe(false);
});

it.each([
  ["/settings/profiles", "Simulator Profiles"],
  ["/settings/providers", "Remote EDA Providers"],
  ["/settings/access", "Access Control"],
  ["/settings/model", "AI Models"],
] as const)("renders the dedicated settings route %s", async (path, heading) => {
  const fetchImpl = stubFetch();
  renderAt(path);
  expect(await screen.findByRole("heading", { name: heading })).toBeTruthy();
  expect(screen.getByRole("navigation", { name: "Settings sections" })).toBeTruthy();
  expect(window.location.pathname).toBe(path);
  expect(fetchImpl.mock.calls.some(([url]) => pathOf(String(url)).startsWith("/v2/"))).toBe(false);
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
  renderAt("/enterprise");
  expect(await screen.findByRole("heading", { name: "Access Control" })).toBeTruthy();
  expect(window.location.pathname).toBe("/settings/access");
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
