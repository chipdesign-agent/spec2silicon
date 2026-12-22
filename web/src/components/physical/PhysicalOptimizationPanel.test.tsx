/** 审阅交互只使用测试 DTO，不冒充真实 Agent/EDA 结果。 */
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { WorkspaceClient } from "../../api/workspace";
import type { EnterpriseClient } from "../../api/enterprise";
import { DEFAULT_OPTIMIZATION_BUDGET, DEFAULT_OPTIMIZATION_TARGETS, type OptimizationView } from "../../api/physicalOptimization";
import { ProductSessionContext } from "../ProductSessionContext";
import { I18nProvider } from "../../i18n/I18nContext";
import { PhysicalOptimizationPanel } from "./PhysicalOptimizationPanel";
import { PhysicalOptimizationWorkspace } from "./PhysicalOptimizationWorkspace";

const SID = "a".repeat(32), DESIGN = "b".repeat(32), SHA = "sha256:" + "c".repeat(64);
const candidate = { candidate_id: "util", kind: "utilization" as const, rationale: "Lower density based on archived evidence", risk: "Area tradeoff", validation: "Inspect the native report", evidence_ids: ["evidence"], core_utilization: 35, placement: null, rtl_path: null, rtl_edit: null };
function view(status: OptimizationView["session"]["status"] = "WAITING_APPROVAL"): OptimizationView {
  return { session: { session_id: SID, actor: "user:fixture", design_id: DESIGN,
    request: { baseline_run_id: SID, verification_run_id: DESIGN, history_run_ids: [], question: "Improve this design", targets: DEFAULT_OPTIMIZATION_TARGETS, budget: DEFAULT_OPTIMIZATION_BUDGET, include_rtl: false, region_context: null },
    status, version: 1, plan_checksum: SHA, created_at: "2026-12-21", event_seq: 1, round: 1, model_calls: 2, total_runs: 0, reason: "", summary: "Review the plan", signoff: false, model: { source: "personal", model: "fixture", revision: 1 } },
    plan: { version: 1, checksum: SHA, evidence_checksum: SHA, proposal: { summary: "Review the plan", findings: [], candidates: [candidate] }, targets: DEFAULT_OPTIMIZATION_TARGETS, budget: DEFAULT_OPTIMIZATION_BUDGET, signoff: false },
    messages: [{ seq: 1, role: "user", text: "Improve this design", created_at: "2026-12-21" }], trials: [] };
}
function api(data = view()) {
  return { optimizationSessions: vi.fn().mockResolvedValue({ items: [{ session_id: SID, design_id: DESIGN, status: data.session.status, summary: "Review" }] }),
    optimizationSession: vi.fn().mockResolvedValue(data), optimizationEvidence: vi.fn().mockResolvedValue({ test_only: true }),
    orfsRuns: vi.fn().mockResolvedValue([]), runs: vi.fn().mockResolvedValue({ items: [] }),
    approveOptimization: vi.fn().mockResolvedValue(view("APPROVED")), editOptimization: vi.fn().mockResolvedValue(data),
    optimizationMessage: vi.fn().mockResolvedValue(data), cancelOptimization: vi.fn().mockResolvedValue(view("STOP_AFTER_CURRENT")),
    physicalExperiments: vi.fn().mockResolvedValue({ items: [] }), createOptimization: vi.fn().mockResolvedValue(data),
  } as unknown as WorkspaceClient;
}
function setup(client: WorkspaceClient, path = `/?optimization=${SID}`, manage = true, wrapper = false) {
  render(<I18nProvider initialLang="en"><MemoryRouter initialEntries={[path]}><ProductSessionContext.Provider value={{ client: {} as EnterpriseClient, scope: null,
    session: { data: { subject: "user:fixture", kind: "user", display_name: "Fixture", issuer: "fixture", via: "session", expires_at: null, csrf_token: null, roles: [], spaces: [] }, loading: false, error: null, refresh: vi.fn(), login: vi.fn(), signOut: vi.fn(), spaces: [], needsLogin: false } }}>
    {wrapper ? <PhysicalOptimizationWorkspace api={client} designId={DESIGN} selected={null} region={null} canManage={manage} onClose={vi.fn()} onOpenRun={vi.fn()} /> :
      <PhysicalOptimizationPanel api={client} designId={DESIGN} selected={null} region={null} canManage={manage} onOpenRun={vi.fn()} />}
  </ProductSessionContext.Provider></MemoryRouter></I18nProvider>);
}
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe("PhysicalOptimizationPanel", () => {
  it("does not execute merely by loading or sending a message", async () => {
    const client = api(); setup(client);
    await screen.findByText("Plan v1");
    expect(client.approveOptimization).not.toHaveBeenCalled();
    fireEvent.change(screen.getByLabelText("Ask physical optimization agent"), { target: { value: "Revise the proposal" } });
    fireEvent.click(screen.getByRole("button", { name: "Revise plan" }));
    await waitFor(() => expect(client.optimizationMessage).toHaveBeenCalledWith(DESIGN, SID, "Revise the proposal", 1));
    expect(client.approveOptimization).not.toHaveBeenCalled();
  });
  it("binds explicit approval to the exact plan checksum and selected candidates", async () => {
    const client = api(); setup(client); vi.spyOn(window, "confirm").mockReturnValue(true);
    await screen.findByText("Plan v1");
    fireEvent.click(screen.getByRole("checkbox", { name: "util · utilization" }));
    fireEvent.click(screen.getByRole("button", { name: "Approve & execute" }));
    await waitFor(() => expect(client.approveOptimization).toHaveBeenCalledWith(DESIGN, SID, {
      expected_version: 1, checksum: SHA, candidate_ids: ["util"], auto_parameters: false, allow_rtl: false }));
  });
  it("canceled approval does not submit", async () => {
    const client = api(); setup(client); vi.spyOn(window, "confirm").mockReturnValue(false);
    await screen.findByText("Plan v1"); fireEvent.click(screen.getByRole("checkbox", { name: "util · utilization" }));
    fireEvent.click(screen.getByRole("button", { name: "Approve & execute" }));
    expect(client.approveOptimization).not.toHaveBeenCalled();
  });
  it("shows server plan errors instead of hiding conflicting inputs", async () => {
    const client = api(); vi.mocked(client.editOptimization).mockRejectedValue(new Error("Plan checksum changed")); setup(client);
    await screen.findByText("Plan v1"); fireEvent.click(screen.getByRole("button", { name: "Edit plan" }));
    fireEvent.click(screen.getByRole("button", { name: "Save new plan version" }));
    expect(await screen.findByRole("alert")).toHaveProperty("textContent", "Plan checksum changed");
  });
  it("keeps read-only users away from approval and writes", async () => {
    setup(api(), undefined, false); await screen.findByText("Plan v1");
    expect(screen.queryByRole("button", { name: "Approve & execute" })).toBeNull();
    expect((screen.getByLabelText("Ask physical optimization agent") as HTMLTextAreaElement).disabled).toBe(true);
  });
  it("does not cancel a server session when unmounted", async () => {
    const client = api(); setup(client); await screen.findByText("Plan v1"); cleanup();
    expect(client.cancelOptimization).not.toHaveBeenCalled();
  });
  it("shows deferred cancellation instead of saying a running tool has stopped", async () => {
    setup(api(view("STOP_AFTER_CURRENT"))); await screen.findByText("Plan v1");
    expect(screen.getByText("Stopping after the active tool run completes.")).toBeTruthy();
  });
  it("keeps Classic experiments reachable next to the Agent", async () => {
    const client = api(); setup(client, undefined, true, true);
    await screen.findByText("Plan v1"); fireEvent.click(screen.getByRole("button", { name: "Classic experiments" }));
    await waitFor(() => expect(client.physicalExperiments).toHaveBeenCalled());
    expect(screen.getByRole("button", { name: "Agent" })).toBeTruthy();
  });
});
