/** 静态协商与字节身份契约；mock不代表已安装工具或真实EDA结果，本轮未执行。 */
import { describe, expect, it, vi } from "vitest";

import type { ArtifactRef, CapabilitiesView, DesignConfiguration } from "./types";
import { artifactText, createClient } from "./client";
import { initialForm, registeredCapability, validateCapabilities } from "../lib/options";

export function declarations(): CapabilitiesView {
  return { api_revision: 3, declaration_only: true, tools_status: "unknown", signoff: false,
    features: { rtl_bundle: true, structured_specification: true, verification_packages: true,
      scene_matrix: true, coverage_quality: true, mutation: true, formal_registered_tasks: true, stage_resume: true },
    input_limits: { inline_rtl_bytes: 65536, bundle_files: 32, source_bytes: 1048576, bundle_bytes: 8388608, formal_tasks: 12 },
    profiles: [{ design: "fifo", verification_package: "enhanced-v1", specification_version: 2,
      parameters: { DATA_WIDTH: 8, DEPTH: 16 }, parameter_values: { DATA_WIDTH: [8], DEPTH: [16] },
      formal_tasks: [{ name: "prove_safety", mode: "prove", depth: 64, path: "registered/enhanced.sby" }],
      visible_suite_ids: ["fifo_enhanced_test", "fifo_test"], hidden_scene_ids: ["private_01", "private_02", "private_03"] }] };
}

function configurationResponse(): DesignConfiguration {
  const parameters = { DATA_WIDTH: 8, DEPTH: 16 };
  return { profile: { design: "fifo", top: "fifo", level: "L0", verification_package: "enhanced-v1",
    ports: [], clocks: [], parameters: Object.entries(parameters).map(([name, value]) => ({ name, value })),
    formal_tasks: declarations().profiles[0]!.formal_tasks, visible_test: "fifo_test", visible_tests: 1,
    hidden_tests: 1, reference_model: "model.py", spec_path: "spec.yaml", golden_rtl: "fifo.sv", profile_digest: "fixture" },
    parameter_values: { DATA_WIDTH: [8], DEPTH: [16] }, specification: { design: "fifo", title: "Fixture only",
      version: 2, parameters, ports: [], functional_requirements: [], corner_cases: [], reset_strategy: "sync", clocking: "clk" } };
}

describe("capability negotiation", () => {
  it("maps a missing endpoint to upgrade required, not an empty artifact result", async () => {
    const fetcher = vi.fn(async () => new Response("{}", { status: 404 }));
    vi.stubGlobal("fetch", fetcher);
    const client = createClient({ baseUrl: "http://fixture" });
    await expect(client.capabilities!()).rejects.toMatchObject({ code: "API_UPGRADE_REQUIRED" });
    await expect(client.searchArtifacts({ q: "rtl" })).rejects.toMatchObject({ code: "API_UPGRADE_REQUIRED" });
    expect(fetcher).toHaveBeenCalledTimes(2);
  });

  it("preserves cancellation and declares no installed-tool status", async () => {
    const fetcher = vi.fn(async (_input: RequestInfo | URL, _init?: RequestInit) => new Response(JSON.stringify(declarations())));
    vi.stubGlobal("fetch", fetcher);
    const signal = new AbortController().signal;
    const result = await createClient({ baseUrl: "http://fixture", token: "fixture" }).capabilities!(signal);
    expect(result.tools_status).toBe("unknown");
    expect(fetcher.mock.calls[0]?.[1]).toMatchObject({ signal });
  });

  it.each([{ ...declarations(), declaration_only: false },
    { ...declarations(), profiles: [{ ...declarations().profiles[0], formal_tasks: [{ name: "invented" }] }] },
    { ...declarations(), tools_status: "installed" }, { ...declarations(), input_limits: {} }])(
    "rejects incomplete or misleading declarations", async (body) => {
      vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(body))));
      await expect(createClient({ baseUrl: "" }).capabilities!()).rejects.toMatchObject({ code: "INVALID_CAPABILITIES" });
    });

  it.each([null, {}, { items: [], total: null }])("does not treat an incomplete artifact response as no artifacts", async (body) => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(body))));
    await expect(createClient({ baseUrl: "" }).listArtifacts("fixture")).rejects.toMatchObject({ code: "INVALID_RESPONSE" });
  });

  it.each([null, {}, { items: [], total: 0 },
    { items: [], total: 0, scanned_runs: 2, scanned_limit: 1, truncated: false }])(
    "rejects incomplete search counts instead of showing no artifacts", async (body) => {
      vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(body))));
      await expect(createClient({ baseUrl: "" }).searchArtifacts({})).rejects.toMatchObject({ code: "INVALID_RESPONSE" });
    });

  it("accepts a real empty search page with its complete scan scope", async () => {
    const body = { items: [], total: 0, scanned_runs: 0, scanned_limit: 50, truncated: false };
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(body))));
    await expect(createClient({ baseUrl: "" }).searchArtifacts({})).resolves.toEqual(body);
  });

  it("matches explicit parameter identity and preserves configuration cancellation", async () => {
    const body = configurationResponse();
    const fetcher = vi.fn(async (_input: RequestInfo | URL, _init?: RequestInit) => new Response(JSON.stringify(body)));
    vi.stubGlobal("fetch", fetcher);
    const signal = new AbortController().signal;
    await expect(createClient({ baseUrl: "" }).designConfiguration("fifo", "enhanced-v1", { DEPTH: 16, DATA_WIDTH: 8 }, signal)).resolves.toEqual(body);
    expect(fetcher.mock.calls[0]![1]).toMatchObject({ signal });
    expect(String(fetcher.mock.calls[0]![0])).toContain("DEPTH=16");
  });

  it.each([null, { ...configurationResponse(), profile: { ...configurationResponse().profile, top: "other" } },
    { ...configurationResponse(), specification: { ...configurationResponse().specification, parameters: { DATA_WIDTH: 8, DEPTH: 4 } } },
    { ...configurationResponse(), profile: { ...configurationResponse().profile, parameters: [] } },
    { ...configurationResponse(), specification: { ...configurationResponse().specification, version: 0 } }])(
    "rejects missing, defaulted or mismatched versioned configuration identities", async (body) => {
      vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(body))));
      await expect(createClient({ baseUrl: "" }).designConfiguration("fifo", "enhanced-v1", { DATA_WIDTH: 8, DEPTH: 16 }))
        .rejects.toMatchObject({ code: "INVALID_RESPONSE" });
    });

  it("rejects silently returned default parameters when a different configuration was requested", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(configurationResponse()))));
    await expect(createClient({ baseUrl: "" }).designConfiguration("fifo", "enhanced-v1", { DATA_WIDTH: 8, DEPTH: 4 }))
      .rejects.toMatchObject({ code: "INVALID_RESPONSE" });
  });

  it("applies declared UTF-8 limits to legacy inline input as well", () => {
    const profile = { ...declarations().profiles[0]!, verification_package: "legacy" as const };
    const capabilities = { ...declarations(), profiles: [profile], input_limits: { ...declarations().input_limits, inline_rtl_bytes: 5 } };
    const form = { ...initialForm(), rtlKind: "inline" as const, rtlText: "中中" };
    expect(validateCapabilities(form, capabilities)).toContain("Inline RTL exceeds the byte limit declared by this server.");
  });

  it("matches parameter sets by value and rejects undeclared formal tasks/features", () => {
    const capabilities = declarations();
    expect(registeredCapability(capabilities, "fifo", "enhanced-v1", { DEPTH: 16, DATA_WIDTH: 8 })).toBeDefined();
    expect(registeredCapability(capabilities, "fifo", "enhanced-v1", { DEPTH: 4, DATA_WIDTH: 8 })).toBeUndefined();
    const form = { ...initialForm(), verificationPackage: "enhanced-v1" as const, formalTasks: ["prove_safety"] };
    expect(validateCapabilities(form, null).length).toBeGreaterThan(0);
    expect(validateCapabilities(form, capabilities)).toEqual([]);
    expect(validateCapabilities({ ...form, formalTasks: ["unregistered"] }, capabilities).length).toBeGreaterThan(0);
    expect(validateCapabilities(form, { ...capabilities, features: { ...capabilities.features, formal_registered_tasks: false } }).length).toBeGreaterThan(0);
    const bundle = { ...form, rtlKind: "bundle" as const, bundleFiles: [{ path: "fifo.sv", role: "source" as const, text: "中中" }] };
    expect(validateCapabilities(bundle, { ...capabilities, input_limits: { ...capabilities.input_limits, source_bytes: 5 } }).length).toBeGreaterThan(0);
    expect(validateCapabilities(initialForm(), null)).toEqual([]);
  });
});

it("verifies downloaded bytes before bundle editing; unknown crypto and mismatches fail closed", async () => {
  const text = "module fifo;\nendmodule\n";
  const bytes = new TextEncoder().encode(text);
  const blob = new Blob([text]);
  Object.defineProperty(blob, "arrayBuffer", { value: async () => bytes.buffer });
  const ref: ArtifactRef = { run_id: "fixture", name: "rtl", version: 1, checksum: `sha256:${"a".repeat(64)}`,
    filename: "fifo.sv", size_bytes: bytes.length, kind: "RTL", media_type: "text/plain",
    phase: null, created_at: "2026-11-21T00:00:00Z", duplicate_of: null };
  const file = { blob, filename: "fifo.sv", checksum: ref.checksum, version: "1" };
  const digest = vi.fn(async () => new Uint8Array(32).fill(170).buffer);
  vi.stubGlobal("crypto", { subtle: { digest } });
  await expect(artifactText(file, ref, 1048576, true)).resolves.toBe(text);
  expect(digest).toHaveBeenCalledWith("SHA-256", bytes.buffer);
  await expect(artifactText(file, { ...ref, size_bytes: bytes.length + 1 }, 1048576, true)).rejects.toThrow();
  await expect(artifactText({ ...file, checksum: null }, { ...ref, checksum: `sha256:${"b".repeat(64)}` }, 1048576, true)).rejects.toThrow(/source bytes/);
  vi.stubGlobal("crypto", {});
  await expect(artifactText(file, ref, 1048576, true)).rejects.toThrow(/unknown/);
});
