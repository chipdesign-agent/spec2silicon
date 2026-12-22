/** 设置页交互与权限边界单测；不替代浏览器或真实后端验证。 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { expect, it, vi } from "vitest";
import { createEnterpriseClient, type SessionV3, type SpaceViewV3 } from "../api/enterprise";
import { ProductSessionContext } from "../components/ProductSessionContext";
import { I18nProvider } from "../i18n/I18nContext";
import { AccessSettingsPage } from "./AccessSettingsPage";

const space: SpaceViewV3 = { tenant: "team", project: "core", workspace: "rtl", tenant_name: "Team", project_name: "Core", workspace_name: "RTL workspace", owner: "user:owner", visibility: "private", role: "developer" };
const data: SessionV3 = { subject: "user:owner", kind: "user", display_name: "Owner", issuer: "local", via: "session", auth_method: "local", expires_at: null, csrf_token: "csrf", roles: [], spaces: [space] };
function mount(path: string, overrides: Partial<ReturnType<typeof createEnterpriseClient>> = {}, sessionData = data) {
  const client = { ...createEnterpriseClient(), ...overrides };
  const session = { data: sessionData, spaces: sessionData.spaces, error: null, loading: false, needsLogin: false, login: vi.fn(), refresh: vi.fn(), signOut: vi.fn() };
  render(<I18nProvider initialLang="en"><MemoryRouter initialEntries={[path]}><ProductSessionContext.Provider value={{ client, session, scope: null }}><Routes><Route path="*" element={<AccessSettingsPage />} /></Routes></ProductSessionContext.Provider></MemoryRouter></I18nProvider>);
  return { client, session };
}
const empty = { items: [], next_cursor: null, total: 0, count: 0, has_more: false, complete: true };

it("shows layered settings without invoking the legacy API on a personal page", async () => {
  const legacyRuns = vi.fn();
  mount("/settings/account/access", { legacyRuns });
  expect(screen.getByRole("navigation", { name: "Settings" })).toBeTruthy();
  expect(screen.getByRole("link", { name: "Security" }).getAttribute("href")).toBe("/settings/account/security");
  expect(screen.queryByRole("link", { name: "History import" })).toBeNull();
  expect(screen.getByRole("heading", { name: "My access" })).toBeTruthy();
  expect(screen.queryByLabelText("Workspace")).toBeNull();
  expect(legacyRuns).not.toHaveBeenCalled();
});

it("creates named tokens with supported permissions and lifetime", async () => {
  const issue = vi.fn().mockResolvedValue({ token: "one-time-secret", token_id: "token-1", expires_at: "2027-01-01T00:00:00Z" });
  const tokens = vi.fn().mockResolvedValue(empty);
  const access = { ...createEnterpriseClient().access, tokens, issue };
  mount("/settings/workspace/tokens", { access });
  fireEvent.click(screen.getByRole("button", { name: "Create service token" }));
  fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Production CI" } });
  fireEvent.click(screen.getByRole("button", { name: "Create token" }));
  await screen.findByText("one-time-secret");
  expect(issue).toHaveBeenCalledWith({ tenant: "team", project: "core", workspace: "rtl" }, { name: "Production CI", role: "developer", ttl_s: 90 * 86400 });
  expect(screen.queryByLabelText("Subject")).toBeNull();
  expect(window.localStorage.getItem("one-time-secret")).toBeNull();
  fireEvent.click(screen.getByLabelText("I have stored this token securely."));
  fireEvent.click(screen.getByRole("button", { name: "Done" }));
  expect(screen.queryByText("one-time-secret")).toBeNull();
});

it("revokes a token from its row after confirmation without asking for its ID", async () => {
  const row = { token_id: "token-1", name: "CI", role: "viewer", status: "active", created_at: "2026-12-01T00:00:00Z", expires_at: "2027-01-01T00:00:00Z", last_used_at: null, issued_by: "Owner" };
  const revokeServiceToken = vi.fn().mockResolvedValue({ ok: true });
  const access = { ...createEnterpriseClient().access, tokens: vi.fn().mockResolvedValue({ ...empty, items: [row], total: 1 }) };
  mount("/settings/workspace/tokens", { access, revokeServiceToken });
  fireEvent.click(await screen.findByRole("button", { name: "Revoke" }));
  expect(revokeServiceToken).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Revoke token" }));
  await waitFor(() => expect(revokeServiceToken).toHaveBeenCalledWith("token-1"));
  expect(screen.queryByLabelText("Token id")).toBeNull();
});

it("protects unconfirmed one-time token values when closing", async () => {
  const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
  try {
    const access = { ...createEnterpriseClient().access, tokens: vi.fn().mockResolvedValue(empty), issue: vi.fn().mockResolvedValue({ token: "secret", expires_at: "2027-01-01T00:00:00Z" }) };
    mount("/settings/workspace/tokens", { access });
    fireEvent.click(screen.getByRole("button", { name: "Create service token" }));
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "CI" } });
    fireEvent.click(screen.getByRole("button", { name: "Create token" }));
    await screen.findByText("secret");
    fireEvent.click(screen.getByRole("button", { name: "Done" }));
    expect(screen.getByText("secret")).toBeTruthy();
    expect(confirm).toHaveBeenCalled();
  } finally { confirm.mockRestore(); }
});

it("does not offer token creation to a viewer", async () => {
  const access = { ...createEnterpriseClient().access, tokens: vi.fn().mockResolvedValue(empty) };
  mount("/settings/workspace/tokens", { access }, { ...data, subject: "user:viewer", spaces: [{ ...space, visibility: "shared", role: "viewer" }] });
  expect(screen.queryByRole("button", { name: "Create service token" })).toBeNull();
});

it("signs out other sessions only after review and preserves the current UI", async () => {
  const revokeOthers = vi.fn().mockResolvedValue({ revoked: 1 });
  const access = { ...createEnterpriseClient().access, sessions: vi.fn().mockResolvedValue({ ...empty, total: 1, items: [{ session_id: "session-1", current: true, status: "active", method: "local", created_at: "2026-12-01T00:00:00Z", expires_at: "2027-01-01T00:00:00Z", user_agent: "", last_seen_at: null }] }), revokeOthers };
  mount("/settings/account/security", { access });
  await screen.findByText("Unknown browser");
  fireEvent.click(screen.getByRole("button", { name: "Sign out other sessions" }));
  expect(revokeOthers).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Confirm sign out" }));
  await waitFor(() => expect(revokeOthers).toHaveBeenCalledOnce());
  expect(screen.getByText("Current session")).toBeTruthy();
});

it("keeps authentication audit unavailable to a team administrator", async () => {
  const audit = vi.fn().mockResolvedValue(empty);
  const roles = [{ tenant: "team", project: null, workspace: null, owner: null, level: "tenant", role: "tenant_admin" as const }];
  mount("/settings/admin/audit", { access: { ...createEnterpriseClient().access, audit } }, { ...data, roles });
  expect(screen.queryByRole("button", { name: "Authentication" })).toBeNull();
  fireEvent.change(screen.getByPlaceholderText("Actor, event or target"), { target: { value: "historical" } });
  fireEvent.click(screen.getByRole("button", { name: "Apply filters" }));
  await waitFor(() => expect(audit).toHaveBeenLastCalledWith("workspace", { q: "historical", tenant: "team" }, "", expect.any(AbortSignal)));
  expect(screen.getByText(/Allowed means permission was granted/)).toBeTruthy();
});
