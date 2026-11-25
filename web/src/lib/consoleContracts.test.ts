/** 新控制台数据契约；夹具仅测展示与请求，不充当仿真证据。 */
import { describe, expect, it, vi } from "vitest";
import { createClient } from "../api/client";
import { countsLine, relativeTime } from "./consoleView";
import { buildRequest, consoleForm, formFromRequest, initialForm, validateForm } from "./options";
import { readRunDraft, RUN_DRAFT_KEY, writeRunDraft } from "./runDraft";

describe("console contracts", () => {
  it("keeps registered defaults and preserves explicit invalid requirements", () => {
    const form = initialForm();
    expect(form.requirement).toBe("");
    const request = buildRequest(consoleForm(form));
    expect(validateForm(consoleForm(form), undefined)).toEqual([]);
    expect(request.options).toMatchObject({ seed: 20261112, timeout_s: 1800,
      max_debug_attempts: 2, trace_format: "none", assertions: false, coverage: false,
      formal_tasks: [], synth: false, schematic: false, backend: false, pdk_id: null });
    expect(request).not.toHaveProperty("resource_profile");
    expect(validateForm(consoleForm({ ...form, requirement: "short" }), undefined)).not.toEqual([]);
    expect(consoleForm({ ...form, rtlKind: "generate" }).requirement).toBe("");
    expect(consoleForm({ ...form, specSource: "llm" }).requirement).toBe("");
  });

  it.each(["small", "medium", "large"] as const)("round-trips only the requested %s profile", (profile) => {
    const request = buildRequest(consoleForm({ ...initialForm(), resourceProfile: profile }));
    expect(request.resource_profile).toBe(profile);
    expect(formFromRequest(request).resourceProfile).toBe(profile);
    expect(request).not.toHaveProperty("cpus");
    expect(request).not.toHaveProperty("trust_level");
  });

  it("persists only known draft fields and strips nested extras", () => {
    const form = { ...initialForm(), resourceProfile: "medium" as const, token: "not-a-real-secret",
      bundleFiles: [{ path: "fifo.sv", role: "source" as const, text: "module fifo; endmodule", token: "not-a-real-secret" }] };
    expect(writeRunDraft(localStorage, form)).toBe(true);
    expect(localStorage.getItem(RUN_DRAFT_KEY)).not.toContain("not-a-real-secret");
    expect(readRunDraft(localStorage)?.resourceProfile).toBe("medium");
    expect(readRunDraft(localStorage)?.bundleFiles[0]).toEqual({ path: "fifo.sv", role: "source", text: "module fifo; endmodule" });
  });

  it.each(["coverageMode", "mutationMode", "resourceProfile", "rtlKind"])("rejects invalid %s drafts", (key) => {
    localStorage.setItem(RUN_DRAFT_KEY, JSON.stringify({ ...initialForm(), [key]: "invalid" }));
    expect(readRunDraft(localStorage)).toBeNull();
  });

  it("handles malformed and unavailable storage without throwing", () => {
    expect(readRunDraft({ getItem: () => "{" })).toBeNull();
    expect(readRunDraft({ getItem: () => { throw new Error("disabled"); } })).toBeNull();
    expect(writeRunDraft({ setItem: () => { throw new Error("quota"); } }, initialForm())).toBe(false);
  });

  it("formats only explicit simulation counts", () => {
    expect(countsLine("visible: tests=7 failures=0 skipped=0; hidden: tests=3 failures=0 skipped=0")).toBe("Public 7/7 · Hidden 3/3");
    expect(countsLine("visible: tests=7 failures=1 skipped=2")).toBe("Public 4/7 (2 skipped)");
    expect(countsLine(null)).toBe("No simulation counts recorded");
    expect(countsLine("visible: tests=1 failures=2 skipped=0")).not.toContain("-1/1");
    expect(countsLine("7/0/0")).toContain("not in the current format");
  });

  it("formats relative time without inventing absent timestamps", () => {
    const now = Date.parse("2026-11-24T12:00:00Z");
    expect(relativeTime("2026-11-24T11:00:00Z", now)).toBe("1h ago");
    expect(relativeTime("2026-11-23T12:00:00Z", now)).toBe("1d ago");
    expect(relativeTime("bad", now)).toBe("Time not recorded");
  });

  it("keeps old list URLs and binds the new pagination query", async () => {
    const fetcher = vi.fn(async (_input: RequestInfo | URL) => new Response(JSON.stringify({ items: [], total: 0 }), {
      headers: { "content-type": "application/json" },
    }));
    vi.stubGlobal("fetch", fetcher);
    const client = createClient({ baseUrl: "", token: "" });
    await client.listRuns(200);
    const legacyUrl = new URL(String(fetcher.mock.calls[0]?.[0]), "http://localhost");
    expect(legacyUrl.pathname + legacyUrl.search).toBe("/v2/runs?limit=200");
    await client.listRuns(50, undefined, { offset: 50, q: " x_%  ", status: "FAILED", sort: "oldest" });
    const url = new URL(String(fetcher.mock.calls[1]?.[0]), "http://localhost");
    expect(Object.fromEntries(url.searchParams)).toEqual({ limit: "50", offset: "50", q: "x_%", status: "FAILED", sort: "oldest" });
    expect(() => client.listRuns(50, undefined, { offset: -1 })).toThrow("Invalid page offset.");
  });
});
