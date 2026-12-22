import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { expect, it, vi } from "vitest";
import type { DesignTimelineRunView, WorkspaceClient } from "../api/workspace";
import { I18nProvider } from "../i18n/I18nContext";
import { DesignRunTimelinePage } from "./DesignRunTimelinePage";

it("renders the design timeline with compact fields and preserves server filters", async () => {
  const run: DesignTimelineRunView = {
    run_id: "a".repeat(32), run_kind: "implementation", design_id: "d".repeat(32),
    design_revision_id: "b".repeat(32), state: "SUCCEEDED", flow: "ORFS",
    runtime_profile: null, platform: "sky130hd", created_at: "2026-12-01T10:00:00Z",
    finished_at: null, result_available: true,
  };
  const designTimeline = vi.fn().mockResolvedValue({ items: [run], total: 1, next_cursor: null, complete: true });
  const api = { designTimeline } as unknown as WorkspaceClient;
  render(<I18nProvider initialLang="en"><MemoryRouter>
    <DesignRunTimelinePage api={api} root="/workspace" designId={run.design_id} />
  </MemoryRouter></I18nProvider>);
  expect(await screen.findByText("1 / 1 runs")).toBeTruthy();
  const link = screen.getByRole("link", { name: run.run_id });
  expect(link.getAttribute("href")).toContain(`/implementation?run=${run.run_id}`);
  fireEvent.mouseEnter(link.parentElement!);
  expect(screen.getByRole("tooltip").textContent).toBe(run.run_id);
  fireEvent.mouseLeave(link.parentElement!);
  fireEvent.change(screen.getByLabelText("State"), { target: { value: "FAILED" } });
  await waitFor(() => expect(designTimeline).toHaveBeenLastCalledWith(run.design_id,
    expect.objectContaining({ states: ["FAILED"], order: "newest" }), expect.any(AbortSignal)));
  expect(screen.queryByText(/Verification, simulation, synthesis/)).toBeNull();
});
