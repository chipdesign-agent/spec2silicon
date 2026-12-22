import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import type { WorkspaceClient, WorkflowProfile, LogicalRunView } from "../../api/workspace";
import { I18nProvider } from "../../i18n/I18nContext";
import { stageAvailable, stageLayers, TaskOverview } from "./TaskOverview";

const workflow: WorkflowProfile = {
  workflow_id: "verify", version: 1,
  stages: ["lint", "sim", "formal"].map((stage_id) => ({ stage_id, kind: stage_id === "sim" ? "simulation" : stage_id })),
  edges: ["sim", "formal"].map((downstream_id) => ({ upstream_id: "lint", downstream_id,
    output_name: "out", input_name: "in", required: true })),
};

describe("task workflow overview", () => {
  it("unifies completion labels but opens the pinned report or the specific physical run", async () => {
    const run = { run_id: "v1", design_id: "d", workflow_id: "verify", state: "PASSED",
      verification_task_id: "task1", manifest: { version: 4 }, spec: { runtime_profile: "verilator" } };
    const api = {
      optimizationActivity: async () => ({ items: [] }),
      runs: async () => ({ items: [run, { ...run, run_id: "v2", state: "RUNNING" }] }),
      orfsRuns: async () => [{ runId: "p1", designId: "d", topModule: "core", status: "succeeded" }],
      notifications: async () => ({ items: [{ event_id: 1, run_id: "v1", kind: "run_manifest_published" }] }),
      designs: async () => ({ items: [] }), taskResources: async () => ({ hosts: [] }),
      run: async () => ({ run, workflow, stages: workflow.stages.map(s => ({ ...s, state: "PASSED" })) }),
    } as unknown as WorkspaceClient;
    render(<I18nProvider initialLang="en"><MemoryRouter>
      <TaskOverview api={api} root="/workspace" onClose={() => {}} />
    </MemoryRouter></I18nProvider>);
    const row = await screen.findByRole("button", { name: /Verification.*Completed/ });
    expect(screen.getByRole("button", { name: /Physical design.*Completed/ })).toBeTruthy();
    const href = (name: string) => screen.getByRole("link", { name }).getAttribute("href");
    const report = "/workspace/reports/v1?design=d&manifest=4";
    expect(href("View report")).toBe(report);
    expect(href("run_manifest_published")).toBe(report);
    expect(href("Run details")).toBe("/workspace/runs/v2?design=d");
    expect(href("View layout")).toBe("/workspace/designs/d/implementation?run=p1");
    fireEvent.click(row);
    await screen.findByRole("link", { name: "simulation" });
    expect(href("simulation")).toBe(report + "&stage=sim");
    expect(href("Configure verification")).toBe("/workspace/designs/d/tasks/task1/verify");
  });

  it("associates live risk and terminal memory issues with their own runs", async () => {
    const api = {
      optimizationActivity: async () => ({ items: [] }),
      runs: async () => ({ items: [{ run_id: "sim", design_id: "d", workflow_id: "verify", state: "RUNNING" }] }),
      orfsRuns: async () => [{ runId: "layout", designId: "d", topModule: "core", status: "failed" }],
      notifications: async () => ({ items: [] }), designs: async () => ({ items: [] }),
      taskResources: async () => ({ hosts: [], runtime_metrics_available: true,
        runtime_samples: [{ run_id: "sim", execution_id: "a", stage: "simulation", risk: "high",
          memory_used_mib: 900, memory_limit_mib: 1024, seconds_to_limit: 12 }],
        recent_issues: [{ run_id: "layout", execution_id: "b", stage: "route", cause: "host_memory_low",
          memory_limit_mib: 13312, available_mib: 13122, reserve_mib: 512 }],
      }),
    } as unknown as WorkspaceClient;
    render(<I18nProvider initialLang="en"><MemoryRouter>
      <TaskOverview api={api} root="/workspace" onClose={() => {}} />
    </MemoryRouter></I18nProvider>);
    const sim = (await screen.findByRole("button", { name: /verify/ })).closest("li")!;
    const layout = (await screen.findByRole("button", { name: /ORFS/ })).closest("li")!;
    expect(sim.textContent).toContain("High OOM risk");
    expect(sim.textContent).toContain("≈ 12s");
    expect(layout.textContent).toContain("Insufficient host RAM");
    expect(layout.textContent).toContain("13824 MiB");
    expect(layout.querySelector("meter")).toBeNull();
  });

  it("keeps branches and locks required dependencies until passed", () => {
    expect(stageLayers(workflow)).toEqual([["lint"], ["sim", "formal"]]);
    expect(stageAvailable("sim", workflow, new Map([["lint", "RUNNING"]]))).toBe(false);
    expect(stageAvailable("sim", workflow, new Map([["lint", "PASSED"]]))).toBe(true);
  });

  it("shows real stage states and links only available stages", async () => {
    const run = { run_id: "run-1", design_id: "design-1", workflow_id: "verify",
      created_at: "2026-12-15T00:00:00Z", state: "RUNNING", spec: { runtime_profile: "verilator" } } as LogicalRunView;
    const api = {
      optimizationActivity: async () => ({ items: [] }),
      runs: async () => ({ items: [run] }), orfsRuns: async () => [],
      notifications: async () => ({ items: [] }), designs: async () => ({ items: [] }),
      taskResources: async () => ({ workspace_allocated: { concurrent: 1, cpus: 2, memory_mib: 512 }, hosts: [],
        runtime_metrics_available: false }),
      run: vi.fn(async () => ({ workflow, stages: [
        { stage_id: "lint", state: "RUNNING" }, { stage_id: "sim", state: "WAITING" },
        { stage_id: "formal", state: "WAITING" },
      ] })),
    } as unknown as WorkspaceClient;
    render(<I18nProvider initialLang="en"><MemoryRouter>
      <TaskOverview api={api} root="/workspace" onClose={() => {}} />
    </MemoryRouter></I18nProvider>);
    fireEvent.click(await screen.findByRole("button", { name: /verify/ }));
    expect((await screen.findByRole("link", { name: "lint" })).getAttribute("href")).toBe("/workspace/designs/design-1/canvas");
    expect(screen.queryByRole("link", { name: "simulation" })).toBeNull();
    expect(screen.getByText("simulation").getAttribute("aria-disabled")).toBe("true");
    expect(screen.getByText(/2 CPU · 512 MiB/)).toBeTruthy();
  });
});
