/** 登录页只验证前端接线；真实密码校验、Cookie 与 CSRF 由后端测试覆盖。 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";

import { ApiError } from "../api/shared";
import type { EnterpriseClient, HealthV3, SessionV3 } from "../api/enterprise";
import { LoginPage } from "./LoginPage";

const SESSION: SessionV3 = {
  subject: "user:local-admin",
  kind: "user",
  display_name: "fixture-user",
  issuer: "local",
  via: "local",
  expires_at: null,
  csrf_token: "fixture-csrf",
  roles: [],
  spaces: [],
};

function health(auth: HealthV3["auth"], overrides: Partial<HealthV3> = {}): HealthV3 {
  return {
    version: "0.3.0",
    mode: "enterprise",
    auth,
    oidc_configured: auth === "oidc",
    local_login_available: auth === "local_token",
    storage_backend: "mysql",
    session_ttl_s: 28800,
    private_break_glass: false,
    legacy_api: true,
    ...overrides,
  };
}

function fakeClient(payload: HealthV3): EnterpriseClient {
  return {
    health: vi.fn(async () => payload),
    localLogin: vi.fn(async () => SESSION),
    loginUrl: vi.fn((returnTo = "/") => `/api/v3/auth/login?return_to=${encodeURIComponent(returnTo)}`),
  } as unknown as EnterpriseClient;
}

function renderLogin(client: EnterpriseClient, entry = "/login?return_to=%2Fruns%2Ffixture-run") {
  return render(
    <MemoryRouter initialEntries={[entry]}>
      <Routes>
        <Route path="/login" element={<LoginPage client={client} />} />
        <Route path="/runs/:runId" element={<h1>Run destination</h1>} />
        <Route path="/workspaces" element={<h1>Workspace destination</h1>} />
      </Routes>
    </MemoryRouter>,
  );
}

describe("LoginPage", () => {
  it("signs in with a developer account, toggles password visibility and returns safely", async () => {
    const client = fakeClient(health("local_token"));
    let resolveLogin!: (session: SessionV3) => void;
    vi.mocked(client.localLogin).mockImplementation(() => new Promise((resolve) => {
      resolveLogin = resolve;
    }));
    renderLogin(client);

    expect(await screen.findByRole("heading", { name: "Welcome back" })).toBeTruthy();
    const username = screen.getByLabelText("Username") as HTMLInputElement;
    const password = screen.getByLabelText("Password") as HTMLInputElement;
    fireEvent.change(username, { target: { value: " fixture-user " } });
    fireEvent.change(password, { target: { value: "fixture-password" } });
    fireEvent.click(screen.getByRole("button", { name: "Show password" }));
    expect(password.type).toBe("text");
    expect(screen.getByRole("button", { name: "Hide password" }).getAttribute("aria-pressed")).toBe("true");
    fireEvent.click(screen.getByRole("button", { name: "Hide password" }));
    expect(password.type).toBe("password");

    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(client.localLogin).toHaveBeenCalledWith({
      username: "fixture-user",
      password: "fixture-password",
    });
    expect((screen.getByRole("button", { name: "Signing in…" }) as HTMLButtonElement).disabled).toBe(true);
    expect(username.disabled).toBe(true);

    resolveLogin(SESSION);
    expect(await screen.findByRole("heading", { name: "Run destination" })).toBeTruthy();
  });

  it("shows a generic English error and clears the password after rejected credentials", async () => {
    const client = fakeClient(health("local_token"));
    vi.mocked(client.localLogin).mockRejectedValue(
      new ApiError(401, "AUTHENTICATION_REQUIRED", "凭据无效", null),
    );
    renderLogin(client);

    const password = await screen.findByLabelText("Password") as HTMLInputElement;
    fireEvent.change(screen.getByLabelText("Username"), { target: { value: "fixture-user" } });
    fireEvent.change(password, { target: { value: "wrong-fixture-password" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));

    expect(await screen.findByRole("alert")).toHaveProperty("textContent", "The username or password is incorrect.");
    expect(password.value).toBe("");
    expect(screen.queryByText("凭据无效")).toBeNull();
  });

  it("retries the health probe after a startup failure", async () => {
    const client = fakeClient(health("local_token"));
    vi.mocked(client.health).mockRejectedValueOnce(new Error("connection refused"));
    renderLogin(client);

    expect(await screen.findByRole("alert")).toHaveProperty("textContent", expect.stringContaining("Sign-in service unavailable"));
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByLabelText("Username")).toBeTruthy();
    expect(client.health).toHaveBeenCalledTimes(2);
  });

  it("offers the OIDC entry point with the validated return path", async () => {
    const client = fakeClient(health("oidc"));
    renderLogin(client, "/login?return_to=%2Fruns%2Ffixture-run%3Ftab%3Devidence");

    const link = await screen.findByRole("link", { name: "Continue with SSO" });
    expect(link.getAttribute("href")).toBe(
      "/api/v3/auth/login?return_to=%2Fruns%2Ffixture-run%3Ftab%3Devidence",
    );
    expect(screen.queryByLabelText("Username")).toBeNull();
    expect(client.loginUrl).toHaveBeenCalledWith("/runs/fixture-run?tab=evidence");
  });

  it("lets an unauthenticated local instance enter the workspace directly", async () => {
    const client = fakeClient(health("none"));
    renderLogin(client);

    expect(await screen.findByRole("note")).toHaveProperty("textContent", expect.stringContaining("Authentication is disabled"));
    const link = screen.getByRole("link", { name: "Open local workspace" });
    expect(link.getAttribute("href")).toBe("/runs/fixture-run");
    expect(screen.queryByLabelText("Password")).toBeNull();
  });

  it("explains that developer sign-in is not configured instead of showing a broken form", async () => {
    const client = fakeClient(health("local_token", { local_login_available: false }));
    renderLogin(client);

    expect(await screen.findByRole("note")).toHaveProperty("textContent", expect.stringContaining("Developer sign-in is not configured"));
    expect(screen.getByText(/python -m scripts\.configure_local_dev_login/)).toBeTruthy();
    expect(screen.queryByLabelText("Username")).toBeNull();
    expect(client.localLogin).not.toHaveBeenCalled();
  });

  it("does not offer an SSO redirect when OIDC is not configured", async () => {
    const client = fakeClient(health("oidc", { oidc_configured: false }));
    renderLogin(client);

    expect(await screen.findByRole("note")).toHaveProperty("textContent", expect.stringContaining("SSO is not configured"));
    expect(screen.queryByRole("link", { name: "Continue with SSO" })).toBeNull();
    expect(client.loginUrl).not.toHaveBeenCalled();
  });

  it("rejects an external return target before rendering any sign-in action", async () => {
    const client = fakeClient(health("oidc"));
    renderLogin(client, "/login?return_to=https%3A%2F%2Fevil.example");

    const link = await screen.findByRole("link", { name: "Continue with SSO" });
    expect(client.loginUrl).toHaveBeenCalledWith("/projects");
    await waitFor(() => expect(link.getAttribute("href")).toContain("%2Fprojects"));
  });
});
