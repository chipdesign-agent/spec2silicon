/**
 * Canvas 页签门禁：作用域只来自已授权的 workspace，legacy run 必须先有映射。
 *
 * 未登录、无 workspace 授权、未映射三种情况都只解释原因，不渲染面板、不猜归属。
 */
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";

import { ApiError } from "../../api/client";
import type { EnterpriseClient, LegacyMappingListV3, SessionV3 } from "../../api/enterprise";
import { EnterpriseAvailabilityProvider } from "../../hooks/useEnterpriseAvailability";
import { view } from "../../test/canvasFixtures";
import { CanvasTab } from "./CanvasTab";

const RUN_ID = "run-20260101-legacy";

const SESSION: SessionV3 = {
  subject: "user:alice",
  kind: "user",
  display_name: "Alice",
  issuer: "https://idp.example.test",
  via: "session",
  expires_at: null,
  csrf_token: "csrf-token",
  roles: [],
  spaces: [
    {
      tenant: "acme",
      tenant_name: "Acme",
      project: "widget",
      project_name: "Widget",
      workspace: "flow",
      workspace_name: "Flow",
      owner: "user:alice",
      visibility: "shared",
      role: "developer",
    },
  ],
};

function mappings(ids: readonly string[]): LegacyMappingListV3 {
  return {
    items: ids.map((legacyRunId) => ({
      legacy_run_id: legacyRunId,
      tenant: "acme",
      project: "widget",
      workspace: "flow",
      owner: "user:alice",
      mapped_by: "user:alice",
      note: "",
      mapped_at: "2026-01-01T00:00:00Z",
    })),
    total: ids.length,
  };
}

interface FakeOptions {
  session?: () => Promise<SessionV3>;
  legacyRuns?: () => Promise<LegacyMappingListV3>;
}

/** 只实现页签用到的四个方法；其余接口由断言保证不会被调用。 */
function fakeClient(options: FakeOptions = {}): EnterpriseClient {
  return {
    loginUrl: (returnTo = "/") => `/api/v3/auth/login?return_to=${encodeURIComponent(returnTo)}`,
    session: options.session ?? (async () => SESSION),
    legacyRuns: options.legacyRuns ?? (async () => mappings([RUN_ID])),
    canvas: async () => view(),
  } as unknown as EnterpriseClient;
}

function renderTab(client: EnterpriseClient) {
  return render(
    <MemoryRouter initialEntries={[`/runs/${RUN_ID}`]}>
      <CanvasTab runId={RUN_ID} client={client} />
    </MemoryRouter>,
  );
}

describe("CanvasTab", () => {
  it("renders the canvas only after the run is mapped to the granted workspace", async () => {
    renderTab(fakeClient());

    expect(await screen.findByText("Structure")).toBeTruthy();
    expect(screen.getByText("Enterprise canvas (read-only)")).toBeTruthy();
    expect(screen.getByText(/Run is mapped to this workspace/)).toBeTruthy();
    expect(screen.queryByText(/not mapped to/)).toBeNull();
  });

  it("refuses to draw anything when the run has no legacy mapping", async () => {
    renderTab(fakeClient({ legacyRuns: async () => mappings([]) }));

    expect(await screen.findByText(/This run is not mapped to acme\/widget\/flow/)).toBeTruthy();
    expect(screen.queryByText("Structure")).toBeNull();
    expect(screen.queryByText("Trajectory")).toBeNull();
  });

  it("offers SSO sign-in instead of reading a session-less API", async () => {
    renderTab(fakeClient({
      session: async () => {
        throw new ApiError(401, "unauthenticated", "Sign in required", null);
      },
    }));

    expect(await screen.findByRole("button", { name: "Sign in with SSO" })).toBeTruthy();
    expect(screen.queryByText("Enterprise scope")).toBeNull();
  });

  it("explains a missing workspace grant instead of inventing a scope", async () => {
    renderTab(fakeClient({
      session: async () => ({
        ...SESSION,
        spaces: SESSION.spaces.map((space) => ({ ...space, project: null, workspace: null })),
      }),
    }));

    expect(await screen.findByText(/no workspace-scoped grant/)).toBeTruthy();
    expect(screen.queryByText("Structure")).toBeNull();
  });

  it("keeps the page read-only and folds technical detail when the enterprise service is down", async () => {
    renderTab(fakeClient({
      session: async () => {
        throw new ApiError(
          502,
          "V3_UNREACHABLE",
          "upstream http://v3:8001 refused (Errno -5)",
          null,
        );
      },
    }));

    const friendly = await screen.findByText(/enterprise service is not available/i);
    expect(friendly.textContent).not.toContain("V3_UNREACHABLE");
    expect(friendly.textContent).not.toContain("http://v3:8001");
    expect(screen.getByText("Technical detail")).toBeTruthy();
    expect(screen.getByText(/\/api\/v3 answered 502 \(V3_UNREACHABLE\)/)).toBeTruthy();
  });

  it("hides the enterprise layer when the capability probe says the service is unavailable", () => {
    const { container } = render(
      <MemoryRouter initialEntries={[`/runs/${RUN_ID}`]}>
        <EnterpriseAvailabilityProvider value="unavailable">
          <CanvasTab runId={RUN_ID} client={fakeClient()} />
        </EnterpriseAvailabilityProvider>
      </MemoryRouter>,
    );

    expect(screen.queryByText("Enterprise canvas (read-only)")).toBeNull();
    expect(screen.queryByText(/enterprise service is not available/i)).toBeNull();
    expect(container.innerHTML).toBe("");
  });
});
