/** 阶段6五页组件验收；HTTP 夹具仅测试接线，不作为真实执行证据。 */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiProvider } from "../api/provider";
import type { CapabilitiesView, DesignView, HealthView, RunDetail, RunSummary, WorkflowReport } from "../api/types";
import { buildRequest, consoleForm, initialForm } from "../lib/options";
import { RUN_DRAFT_KEY, writeRunDraft } from "../lib/runDraft";
import { DashboardPage } from "./DashboardPage";
import { DesignsPage } from "./DesignsPage";
import { NewRunPage } from "./NewRunPage";
import { RunDetailPage } from "./RunDetailPage";
import { RunsPage } from "./RunsPage";

const design: DesignView = {
  design: "fifo", top: "fifo", display_name: "Synchronous FIFO", summary: "Buffered synchronous data transfer.",
  difficulty: "basic", level: "L1", ports: [{ name: "clk", direction: "input", width: 1 }],
  parameters: [{ name: "DATA_WIDTH", value: 8 }, { name: "DEPTH", value: 16 }], clocks: [],
  visible_tests: 7, hidden_tests: 3, verification_package: "legacy", formal_tasks: [],
  visible_suites: [], hidden_suite_present: true, scene_matrix_present: false,
  assets: [{ label: "Reference RTL", kind: "rtl" }],
};
const caps: CapabilitiesView = {
  api_revision: 3, declaration_only: true, tools_status: "unknown", signoff: false,
  features: { console_wizard: true, run_queries: true, resource_profiles: true },
  input_limits: { inline_rtl_bytes: 65536, bundle_files: 32, source_bytes: 1048576, bundle_bytes: 8388608, formal_tasks: 3 },
  profiles: [{ design: "fifo", verification_package: "legacy", specification_version: 1,
    parameters: { DATA_WIDTH: 8, DEPTH: 16 }, parameter_values: { DATA_WIDTH: [8], DEPTH: [16] },
    formal_tasks: [], visible_suite_ids: ["public"], hidden_scene_ids: [] }],
};
const summary: RunSummary = {
  run_id: "console-fixture-run", design: "fifo", status: "BLOCKED", submitted_at: "2026-11-24T10:00:00Z",
  started_at: null, finished_at: "2026-11-24T10:01:00Z", isolation: { effective: "docker" },
  counts: null, artifact_count: 0, reason: "Tool not installed",
};
const health: HealthView = {
  status: "OK", version: "fixture", auth: "none", isolation: { effective: "docker", resources: { profile: "small" } },
  designs: ["fifo"], runs: { total: 1, blocked: 1, passed: 0 },
  state: { backend: "memory", schema_version: 1, cors_origins: [] },
};
const detail: RunDetail = { ...summary, environment: null, request: buildRequest(consoleForm(initialForm())),
  report: null, report_artifact: null, errors: [], history: [], artifacts: [] };

function Location() {
  const location = useLocation();
  return <output data-testid="location">{location.pathname}{location.search}</output>;
}
function mount(url: string, healthData = health) {
  return render(<ApiProvider><MemoryRouter initialEntries={[url]}><Routes>
    <Route path="/" element={<DashboardPage health={{ data: healthData, error: null, loading: false, refresh: vi.fn() }} />} />
    <Route path="/runs" element={<RunsPage />} />
    <Route path="/runs/new" element={<NewRunPage />} />
    <Route path="/runs/:runId" element={<RunDetailPage />} />
    <Route path="/designs" element={<DesignsPage />} />
  </Routes><Location /></MemoryRouter></ApiProvider>);
}
function stubApi(run = detail) {
  const posts: unknown[] = [], calls: string[] = [];
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = String(input), url = new URL(path, "http://localhost"); calls.push(path);
    let body: unknown;
    if (url.pathname === "/v2/capabilities") body = caps;
    else if (url.pathname === "/v2/designs") body = { items: [design], total: 1 };
    else if (url.pathname === "/v2/designs/fifo") body = { profile: design, parameter_values: caps.profiles[0]!.parameter_values,
      specification: { design: "fifo", version: 1, parameters: { DATA_WIDTH: 8, DEPTH: 16 }, ports: [], functional_requirements: [], corner_cases: [] } };
    else if (init?.method === "POST") { posts.push(JSON.parse(String(init.body))); body = { run_id: summary.run_id, status: "PENDING" }; }
    else if (url.pathname === "/v2/runs") {
      const q = url.searchParams.get("q");
      body = { items: q && !"fifo".includes(q.toLowerCase()) ? [] : [summary], total: 200,
        offset: Number(url.searchParams.get("offset") ?? 0), limit: 50, has_more: true, status_counts: { BLOCKED: 200 } };
    } else body = run;
    return new Response(JSON.stringify(body), { status: 200, headers: { "content-type": "application/json" } });
  }));
  return { posts, calls };
}

beforeEach(() => { localStorage.clear(); stubApi(); });

describe("new console views", () => {
  it("uses identical guided/expert previews and submission with unchanged defaults", async () => {
    const { posts } = stubApi();
    mount("/runs/new?design=fifo");
    await screen.findByRole("navigation", { name: "New run steps" });
    expect(screen.getByRole("button", { name: "2. RTL source" }).getAttribute("aria-current")).toBe("step");
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));
    expect(screen.queryByRole("textbox", { name: "Describe the behaviour to build" })).toBeNull();
    expect(screen.queryByRole("combobox", { name: "LLM mode" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Show" }));
    fireEvent.change(screen.getByLabelText("Resource profile"), { target: { value: "medium" } });
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));
    const preview = JSON.parse(screen.getByTestId("request-preview").textContent || "null");
    expect(preview.resource_profile).toBe("medium");
    fireEvent.click(screen.getByRole("button", { name: "Expert mode" }));
    expect(JSON.parse(screen.getByTestId("request-preview").textContent || "null")).toEqual(preview);
    fireEvent.click(screen.getByRole("button", { name: "Submit run" }));
    await waitFor(() => expect(posts).toEqual([preview]));
  });

  it("restores a local draft and lets the error summary return to its field", async () => {
    writeRunDraft(localStorage, { ...initialForm(), seed: "-1", resourceProfile: "large" });
    mount("/runs/new");
    await screen.findByRole("navigation", { name: "New run steps" });
    fireEvent.click(screen.getByRole("button", { name: "4. Confirm" }));
    fireEvent.click(screen.getByRole("button", { name: "Seed must be an integer between 0 and 2147483647." }));
    await waitFor(() => expect(document.activeElement).toBe(screen.getByLabelText("Seed")));
    expect((screen.getByLabelText("Seed") as HTMLInputElement).value).toBe("-1");
    expect(JSON.parse(localStorage.getItem(RUN_DRAFT_KEY) || "null").resourceProfile).toBe("large");
  });

  it("searches and paginates on the server, with reason and concise run labels", async () => {
    const { calls } = stubApi();
    mount("/runs");
    await screen.findByText("1 of 200 matching runs");
    expect(screen.getByRole("link", { name: "Synchronous FIFO · 1" }).title).toBe(summary.run_id);
    expect(screen.queryByRole("columnheader", { name: "Artifacts" })).toBeNull();
    expect(screen.getByRole("columnheader", { name: "Reason" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Next page" }));
    await waitFor(() => expect(calls.some((url) => url.includes("offset=50"))).toBe(true));
    fireEvent.change(screen.getByRole("textbox", { name: "Search runs" }), { target: { value: "missing" } });
    await waitFor(() => expect(calls.some((url) => url.includes("offset=0") && url.includes("q=missing"))).toBe(true));
    expect((screen.getByRole("button", { name: "Compare (0/2)" }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByRole("button", { name: "Compare (0/2)" }).title).toContain("Select exactly 2");
  });

  it("opens a run by clicking a non-interactive row cell", async () => {
    mount("/runs");
    const reason = await screen.findByText("Tool not installed");
    fireEvent.click(reason);
    expect(screen.getByTestId("location").textContent).toBe(`/runs/${summary.run_id}`);
  });

  it("shares design cards and opens accessible details only on demand", async () => {
    mount("/designs");
    await screen.findByText("Synchronous FIFO");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.queryByText("Reference RTL")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Details" }));
    const drawer = screen.getByRole("dialog", { name: "Synchronous FIFO registration" });
    expect(within(drawer).getByText("Reference RTL · rtl")).toBeTruthy();
    expect(within(drawer).queryByLabelText("Registered verification package")).toBeNull();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "New run" }));
    await screen.findByRole("navigation", { name: "New run steps" });
    expect(screen.getByRole("button", { name: "2. RTL source" }).getAttribute("aria-current")).toBe("step");
  });

  it("filters the catalogue and offers a table without exposing assets by default", async () => {
    mount("/designs");
    await screen.findByText("Synchronous FIFO");
    fireEvent.change(screen.getByRole("combobox", { name: "View" }), { target: { value: "table" } });
    expect(screen.getByRole("columnheader", { name: "Difficulty" })).toBeTruthy();
    fireEvent.change(screen.getByRole("textbox", { name: "Search designs" }), { target: { value: "absent" } });
    expect(screen.getByText("No registered designs match these filters.")).toBeTruthy();
  });

  it("condenses Overview and hides attention when there are no affected runs", async () => {
    mount("/", { ...health, runs: { total: 1, passed: 1 } });
    await screen.findByRole("link", { name: "Synchronous FIFO · 1" });
    expect(screen.getByText("Service healthy")).toBeTruthy();
    expect(screen.queryByRole("heading", { name: "Needs attention" })).toBeNull();
    expect(screen.queryByRole("heading", { name: "Run counts" })).toBeNull();
    expect(screen.getByText(/System status · normal/).closest("details")?.open).toBe(false);
  });

  it("never fabricates missing run environment or exposes identity in the default detail", async () => {
    const projectedReport = { schema_version: 2, options: { ...detail.request!.options, coverage: true }, stages: [],
      simulation_status: "NOT_RUN", signoff: false, status: "BLOCKED", verification_identity: { verification_digest: "a".repeat(64) } } as unknown as WorkflowReport;
    stubApi({ ...detail, report: projectedReport });
    const { container } = mount(`/runs/${summary.run_id}`);
    await screen.findByRole("button", { name: "View failure reasons" });
    expect(container.textContent).not.toContain("unknown");
    expect(container.textContent).not.toContain("a".repeat(64));
    expect(screen.queryByText("medium")).toBeNull();
    expect(screen.getByText(/Coverage · requested, not executed/)).toBeTruthy();
    expect(screen.getByText(/Synthesis · not requested/)).toBeTruthy();
    expect(screen.getByText(/Effective resources were not recorded/)).toBeTruthy();
    expect(screen.getByText("Technical details").closest("details")?.open).toBe(false);
  });

  it("keeps a summary-only report from blanking the page and invents no verdict", async () => {
    stubApi({ ...detail, status: "PASSED", report: { run_id: summary.run_id, status: "PASSED", tests: 7, failures: 0 } as unknown as WorkflowReport });
    const { container } = mount(`/runs/${summary.run_id}`);
    await screen.findByText("Summary report only");
    expect(container.textContent).toContain("stored a summary report without stage-level results");
    expect(container.textContent).not.toContain("This run finished without a report artifact.");
    expect(container.textContent).not.toContain("unknown");
  });
});
