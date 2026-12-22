/** 组件测试只证明真实端点接线和状态门禁，不宣称完成企业 IdP 登录。 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { createEnterpriseClient } from "../../api/enterprise";
import { IdentitySettingsPanel } from "./IdentitySettingsPanel";

const draft = { version: "v1", config: { issuer: "https://idp.test", client_id: "chipdesign", scopes: "openid profile email", groups_claim: "groups", token_auth_method: "none", grants: [] }, secret_present: false, secret_hint: "", source: "database", created_at: "2026-01-01" };
const configuration = { policy: { policy_revision: 2, active_version: null, draft_version: "v1", local_enabled: true, activated_versions: [] }, active: null, draft, redirect_uri: "https://chipdesign.test/api/v3/auth/callback", test_redirect_uri: "https://chipdesign.test/api/v3/auth/oidc-test/callback", recovery_configured: false, auth_mode: "oidc" };
function setup() {
  const requests: Array<{ path: string; init: RequestInit | undefined }> = [];
  const fetchImpl = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
    const path = String(url); requests.push({ path, init });
    if (path.endsWith("/health")) return Response.json({ auth: "oidc", oidc_configured: false, local_login_available: true });
    if (path.endsWith("/auth/session")) return Response.json({ csrf_token: "csrf-test" });
    if (path.endsWith("/config")) return Response.json(configuration);
    if (path.endsWith("/connection-tests")) return Response.json({ operation_id: "test", kind: "connection", version: "v1", state: "passed", detail: "Discovery verified; no login performed", expires_at: new Date(Date.now()+100000).toISOString() });
    return Response.json({ ...draft, version: "v2" });
  });
  render(<IdentitySettingsPanel client={createEnterpriseClient({ fetchImpl })} />);
  return requests;
}
afterEach(() => vi.restoreAllMocks());
describe("instance OIDC settings", () => {
  it("shows actual active/draft state without a tenant selector", async () => {
    setup(); await screen.findByDisplayValue("https://idp.test");
    expect(screen.queryByLabelText("Tenant")).toBeNull();
    expect((screen.getByRole("button", { name: "Activate verified draft" }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText("No secret")).toBeTruthy();
  });
  it("saves only a draft with policy If-Match and CSRF", async () => {
    const requests = setup(); await screen.findByDisplayValue("https://idp.test");
    fireEvent.change(screen.getByLabelText("Client ID"), { target: { value: "new-client" } });
    fireEvent.click(screen.getByRole("button", { name: "Save draft" }));
    await waitFor(() => expect(requests.some((r) => r.path.endsWith("/oidc/versions") && r.init?.method === "POST")).toBe(true));
    const request = requests.find((r) => r.path.endsWith("/oidc/versions") && r.init?.method === "POST")!;
    expect(new Headers(request.init!.headers).get("If-Match")).toBe("2");
    expect(new Headers(request.init!.headers).get("X-CSRF-Token")).toBe("csrf-test");
    expect(requests.some((r) => r.path.endsWith("/activate"))).toBe(false);
  });
  it("connection success never enables activation without a login proof", async () => {
    setup(); await screen.findByDisplayValue("https://idp.test");
    fireEvent.click(screen.getByRole("button", { name: "Test connection" }));
    await screen.findByText("Discovery verified; no login performed");
    expect((screen.getByRole("button", { name: "Activate verified draft" }) as HTMLButtonElement).disabled).toBe(true);
  });
});
