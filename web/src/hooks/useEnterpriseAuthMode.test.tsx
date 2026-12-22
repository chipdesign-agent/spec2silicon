/** 鉴权模式探测：只认 200 + 已知取值；开发警示只对非 OIDC 模式出现。 */
import { describe, expect, it } from "vitest";

import { devModeNotice, fetchAuthMode, toAuthMode } from "./useEnterpriseAuthMode";

function jsonResponse(status: number, body: unknown): Response {
  return {
    status,
    json: async () => body,
  } as Response;
}

describe("toAuthMode", () => {
  it("keeps known modes and maps anything else to unknown", () => {
    expect(toAuthMode("oidc")).toBe("oidc");
    expect(toAuthMode("local")).toBe("local");
    expect(toAuthMode("local_token")).toBe("local_token");
    expect(toAuthMode("none")).toBe("none");
    expect(toAuthMode("kerberos")).toBe("unknown");
    expect(toAuthMode(undefined)).toBe("unknown");
  });
});

describe("fetchAuthMode", () => {
  it("reads the auth field from health", async () => {
    const fetchImpl = (async () => jsonResponse(200, { auth: "local_token" })) as unknown as typeof fetch;
    await expect(fetchAuthMode({ fetchImpl })).resolves.toBe("local_token");
  });

  it("returns unknown on non-200, bad payload or network error", async () => {
    const notReady = (async () => jsonResponse(503, {})) as unknown as typeof fetch;
    const badPayload = (async () => jsonResponse(200, { auth: 42 })) as unknown as typeof fetch;
    const failing = (async () => {
      throw new Error("connection refused");
    }) as unknown as typeof fetch;
    await expect(fetchAuthMode({ fetchImpl: notReady })).resolves.toBe("unknown");
    await expect(fetchAuthMode({ fetchImpl: badPayload })).resolves.toBe("unknown");
    await expect(fetchAuthMode({ fetchImpl: failing })).resolves.toBe("unknown");
  });
});

describe("devModeNotice", () => {
  it("is shown only for local_token and none", () => {
    expect(devModeNotice("oidc")).toBeNull();
    expect(devModeNotice("local")).toBeNull();
    expect(devModeNotice("unknown")).toBeNull();
    expect(devModeNotice("local_token")).toContain("Development mode");
    expect(devModeNotice("local_token")).toContain("local developer account");
    expect(devModeNotice("local_token")).toContain("CLI and CI");
    expect(devModeNotice("none")).toContain("authentication is disabled");
  });
});
