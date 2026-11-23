/** 运行时配置：/config.json 读取、非法值退回同源、超时不会拖住启动。 */
import { describe, expect, it, vi } from "vitest";

import { loadRuntimeConfig, normalizeApiBaseUrl, SAME_ORIGIN } from "./runtimeConfig";

function jsonResponse(body: unknown, status = 200): Response {
  return { ok: status >= 200 && status < 300, status, json: async () => body } as Response;
}

describe("normalizeApiBaseUrl", () => {
  it("accepts an empty value, a relative path or an http(s) origin", () => {
    expect(normalizeApiBaseUrl("")).toBe(SAME_ORIGIN);
    expect(normalizeApiBaseUrl("  /console/  ")).toBe("/console");
    expect(normalizeApiBaseUrl("https://console.example.test/")).toBe("https://console.example.test");
  });

  it("falls back to same origin for protocol-relative, opaque or non-string values", () => {
    expect(normalizeApiBaseUrl("//evil.example")).toBe(SAME_ORIGIN);
    expect(normalizeApiBaseUrl("javascript:alert(1)")).toBe(SAME_ORIGIN);
    expect(normalizeApiBaseUrl("ftp://example.test")).toBe(SAME_ORIGIN);
    expect(normalizeApiBaseUrl(42)).toBe(SAME_ORIGIN);
    expect(normalizeApiBaseUrl(undefined)).toBe(SAME_ORIGIN);
  });
});

describe("loadRuntimeConfig", () => {
  it("reads api_base_url from /config.json without caching", async () => {
    const fetchImpl = vi.fn(async () => jsonResponse({ api_base_url: "/console/" }));

    await expect(
      loadRuntimeConfig({ fetchImpl: fetchImpl as unknown as typeof fetch }),
    ).resolves.toEqual({ apiBaseUrl: "/console" });
    expect(fetchImpl).toHaveBeenCalledWith(
      "/config.json",
      expect.objectContaining({ cache: "no-store" }),
    );
  });

  it("falls back to same origin when the file is missing or not JSON", async () => {
    const missing = vi.fn(async () => jsonResponse("not found", 404));
    const broken = vi.fn(async () => ({ ok: true, status: 200, json: async () => { throw new Error("bad json"); } } as unknown as Response));

    await expect(
      loadRuntimeConfig({ fetchImpl: missing as unknown as typeof fetch }),
    ).resolves.toEqual({ apiBaseUrl: SAME_ORIGIN });
    await expect(
      loadRuntimeConfig({ fetchImpl: broken as unknown as typeof fetch }),
    ).resolves.toEqual({ apiBaseUrl: SAME_ORIGIN });
  });

  it("does not hang the app when the config request never answers", async () => {
    const hanging = vi.fn(
      (_input: RequestInfo | URL, init?: RequestInit) =>
        new Promise<Response>((_resolve, reject) => {
          init?.signal?.addEventListener("abort", () => reject(new Error("aborted")));
        }),
    );

    await expect(
      loadRuntimeConfig({ fetchImpl: hanging as unknown as typeof fetch, timeoutMs: 5 }),
    ).resolves.toEqual({ apiBaseUrl: SAME_ORIGIN });
  });
});
