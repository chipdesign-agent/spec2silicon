import { describe, expect, it, vi } from "vitest";

import { createEnterpriseClient,
  type HealthV3,
  type LegacyArtifactListV3,
  type LegacyReportV3,
  type LegacyRunDetailV3,
  type SessionV3,
  type SpaceRefV3,
} from "./enterprise";

const HEALTH: HealthV3 = {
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

const SESSION: SessionV3 = {
  subject: "user:local-admin",
  kind: "user",
  display_name: "fixture-user",
  issuer: "local",
  via: "local",
  expires_at: null,
  csrf_token: "new-csrf-token",
  roles: [],
  spaces: [],
};

const SPACE: SpaceRefV3 = { tenant: "acme", project: "chip", workspace: "main" };
it("sends a model choice only for new model requests and cancels the old workspace binding", async () => {
  const seen: Headers[] = [];
  const client = createEnterpriseClient({ fetchImpl: async (_url, init) => {
    seen.push(new Headers(init?.headers));
    return new Response(JSON.stringify({}), { status: 200 });
  } });
  const pending = new AbortController();
  const choice = { source: "organization" as const, connection_id: "corp" };
  const workspace = client.workspace(SPACE, () => ({ selection: choice, subject: "user:fixture", signal: pending.signal }));
  await workspace.startDebug("1".repeat(32), "simulation");
  await workspace.resumeDebug("1".repeat(32));
  expect(JSON.parse(seen[0]!.get("X-CDA-Model-Selection")!)).toEqual(choice);
  expect(seen[0]!.get("X-CDA-Model-Subject")).toBe("user:fixture");
  expect(seen[1]!.has("X-CDA-Model-Selection")).toBe(false);
  pending.abort();
  await expect(workspace.startDebug("1".repeat(32), "simulation")).rejects.toMatchObject({ name: "AbortError" });
  expect(seen).toHaveLength(2);
});

const LEGACY_RUN_ID = "legacy-run-1";
const LEGACY_BASE = `/api/v3/workspaces/${SPACE.tenant}/${SPACE.project}/${SPACE.workspace}/legacy-runs/${LEGACY_RUN_ID}`;
const ARTIFACT = {
  name: "rtl",
  version: 1,
  filename: "fifo.sv",
  size_bytes: 22,
  media_type: "text/plain",
  kind: "rtl",
};
const REPORT: LegacyReportV3 = {
  run_id: LEGACY_RUN_ID,
  design: "fifo",
  status: "PASSED",
  simulation_status: "PASSED",
  signoff: false,
  stages: [{ stage: "simulation", status: "PASSED", attempt: 1 }],
};
const DETAIL: LegacyRunDetailV3 = {
  run_id: LEGACY_RUN_ID,
  design: "fifo",
  status: "PASSED",
  submitted_at: "2026-01-01T00:00:00Z",
  started_at: null,
  finished_at: null,
  isolation: {},
  environment: null,
  counts: "tests=1 failures=0",
  reason: null,
  provenance_status: "verified_bound",
  archive_classification: "original_public",
  report: REPORT,
  report_artifact: {
    name: "fifo_v2_export",
    version: 1,
    filename: "fifo_v2_export.zip",
    size_bytes: 128,
    media_type: "application/zip",
    kind: "report",
  },
  errors: [],
  artifact_count: 1,
  artifacts: [ARTIFACT],
};
const ARTIFACTS: LegacyArtifactListV3 = { items: [ARTIFACT], total: 1 };

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

describe("enterprise authentication client", () => {
  it("loads health with same-origin credentials", async () => {
    const fetchImpl = vi.fn<typeof fetch>(async () => json(HEALTH));
    const client = createEnterpriseClient({ fetchImpl });

    await expect(client.health()).resolves.toEqual(HEALTH);
    expect(fetchImpl).toHaveBeenCalledWith("/api/v3/health", expect.objectContaining({
      credentials: "include",
    }));
  });

  it("logs in without an old CSRF header, then adopts the new session CSRF token", async () => {
    const requests: Array<{ url: string; init?: RequestInit }> = [];
    const responses = [
      json({ ok: true, detail: "local_login_succeeded" }),
      json(SESSION),
      json({ ok: true, detail: "signed_out" }),
    ];
    const fetchImpl = vi.fn<typeof fetch>(async (input, init) => {
      requests.push({ url: String(input), init });
      return responses.shift()!;
    });
    const client = createEnterpriseClient({ fetchImpl });

    await expect(client.localLogin({
      username: "fixture-user",
      password: "fixture-password",
    })).resolves.toEqual(SESSION);
    await client.logout();

    expect(requests.map((request) => request.url)).toEqual([
      "/api/v3/auth/local/login",
      "/api/v3/auth/session",
      "/api/v3/auth/logout",
    ]);
    const loginHeaders = new Headers(requests[0]?.init?.headers);
    expect(loginHeaders.get("X-CSRF-Token")).toBeNull();
    expect(loginHeaders.get("Content-Type")).toBe("application/json");
    expect(requests[0]?.init?.credentials).toBe("include");
    expect(JSON.parse(String(requests[0]?.init?.body))).toEqual({
      username: "fixture-user",
      password: "fixture-password",
    });
    const logoutHeaders = new Headers(requests[2]?.init?.headers);
    expect(logoutHeaders.get("X-CSRF-Token")).toBe("new-csrf-token");
  });

  it("does not read a session after a rejected local login", async () => {
    const fetchImpl = vi.fn<typeof fetch>(async () => json({
      code: "AUTHENTICATION_REQUIRED",
      message: "invalid credentials",
    }, 401));
    const client = createEnterpriseClient({ fetchImpl });

    await expect(client.localLogin({
      username: "fixture-user",
      password: "wrong-fixture-password",
    })).rejects.toMatchObject({ status: 401 });
    expect(fetchImpl).toHaveBeenCalledTimes(1);
  });

  it("reads native legacy history only through v3 workspace endpoints", async () => {
    const requests: Array<{ url: string; init?: RequestInit }> = [];
    const responses = [json(DETAIL), json(REPORT), json(ARTIFACTS)];
    const fetchImpl = vi.fn<typeof fetch>(async (input, init) => {
      requests.push({ url: String(input), init });
      return responses.shift()!;
    });
    const client = createEnterpriseClient({ fetchImpl });
    const controller = new AbortController();

    await expect(client.legacyRun(SPACE, LEGACY_RUN_ID, controller.signal)).resolves.toEqual(DETAIL);
    await expect(client.legacyReport(SPACE, LEGACY_RUN_ID, controller.signal)).resolves.toEqual(REPORT);
    await expect(client.legacyArtifacts(SPACE, LEGACY_RUN_ID, controller.signal)).resolves.toEqual(ARTIFACTS);

    expect(requests.map((request) => request.url)).toEqual([
      LEGACY_BASE,
      `${LEGACY_BASE}/report`,
      `${LEGACY_BASE}/artifacts`,
    ]);
    for (const request of requests) {
      expect(request.url.startsWith("/api/v3/")).toBe(true);
      expect(request.url.includes("/v2/")).toBe(false);
      expect(request.init?.credentials).toBe("include");
      expect(request.init?.signal).toBe(controller.signal);
      expect(new Headers(request.init?.headers).get("Accept")).toBe("application/json");
    }
  });

  it("downloads fixed legacy artifact and export versions with response metadata", async () => {
    const artifactText = "module fifo; endmodule\n";
    const artifactBlob = new Blob([artifactText], { type: "text/plain" });
    const exportText = "zip-bytes";
    const exportBlob = new Blob([exportText], { type: "application/zip" });
    const responses = [
      new Response(artifactText, { status: 200, headers: {
        "content-type": "text/plain",
        "content-disposition": 'attachment; filename="fifo.sv"',
        "x-artifact-checksum": "sha256:rtl",
        "x-artifact-version": "1",
      } }),
      new Response(exportText, { status: 200, headers: {
        "content-type": "application/zip",
        "content-disposition": 'attachment; filename="legacy-run-1-export.zip"',
        "x-artifact-checksum": "sha256:export",
        "x-artifact-version": "1",
        "x-export-package": "diagnostic",
      } }),
    ];
    const requests: string[] = [];
    const fetchImpl = vi.fn<typeof fetch>(async (input, init) => {
      requests.push(String(input));
      expect(init?.credentials).toBe("include");
      return responses.shift()!;
    });
    const client = createEnterpriseClient({ fetchImpl });
    const controller = new AbortController();

    const artifact = await client.downloadLegacy(
      SPACE,
      LEGACY_RUN_ID,
      { name: "rtl", filename: "fifo.sv", version: 1 },
      controller.signal,
    );
    expect(artifact).toMatchObject({ filename: "fifo.sv", checksum: "sha256:rtl", version: "1" });
    expect(artifact.blob).toBeInstanceOf(Blob);
    expect(artifact.blob.size).toBe(artifactBlob.size);
    expect(artifact.blob.type).toBe("text/plain");

    const exported = await client.downloadLegacyExport(SPACE, LEGACY_RUN_ID, 1, controller.signal);
    expect(exported).toMatchObject({
      filename: "legacy-run-1-export.zip",
      checksum: "sha256:export",
      version: "1",
    });
    expect(exported.blob).toBeInstanceOf(Blob);
    expect(exported.blob.size).toBe(exportBlob.size);
    expect(exported.blob.type).toBe("application/zip");
    expect(requests).toEqual([
      `${LEGACY_BASE}/artifacts/rtl?version=1`,
      `${LEGACY_BASE}/export?version=1`,
    ]);
    expect(requests.every((url) => url.startsWith("/api/v3/") && !url.includes("/v2/"))).toBe(true);
  });
});
