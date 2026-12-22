import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { expect, it, vi } from "vitest";

import { createEnterpriseClient } from "../api/enterprise";
import { WorkspaceTasksPage } from "./WorkspaceTasksPage";

const scope = { tenant: "tenant", project: "project", workspace: "main" };
const root = "/workspaces/tenant/project/main";
const apiRoot = "/api/v3/workspaces/tenant/project/main";
const designId = "d".repeat(32);

function json(body: unknown): Response {
  return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
}

it("shows a unified task entry and links each task to its design and latest run", async () => {
  const requests: string[] = [];
  const fetchImpl = vi.fn<typeof fetch>(async (input) => {
    const url = new URL(String(input), "http://localhost");
    requests.push(`${url.pathname}${url.search}`);
    if (url.pathname === `${apiRoot}/designs`) return json({ items: [{
      design_id: designId, design_key: "fifo", display_name: "FIFO",
      top_module: "fifo", head_revision_id: null, head_seq: 0, draft_version: 1,
    }] });
    if (url.pathname === `${apiRoot}/tasks`) return json({ items: [{
      task_id: "t".repeat(32), design_id: designId, task_key: "basic", name: "Basic FIFO",
      description: "", status: "active", version: 1, checksum: "sha256:test",
      created_by: "user:test", created_at: "2026-01-01T00:00:00Z", updated_by: "user:test",
      updated_at: "2026-01-02T00:00:00Z", latest_plan_version_id: "p".repeat(32), latest_plan_version: 2,
      run_count: 3, latest_run_id: "r".repeat(32), latest_run_state: "PASSED", latest_run_href: null,
    }], total: 1, next_cursor: null, has_more: false, complete: true,
      filters: { design_id: null, include_archived: false, limit: 50 } });
    throw new Error(`Unexpected request: ${url.pathname}${url.search}`);
  });
  const api = createEnterpriseClient({ fetchImpl }).workspace(scope);

  render(<MemoryRouter><WorkspaceTasksPage api={api} root={root} /></MemoryRouter>);

  expect(await screen.findByRole("heading", { name: "Tasks" })).toBeTruthy();
  expect(await screen.findByRole("link", { name: "Basic FIFO" })).toBeTruthy();
  expect(screen.getByRole("link", { name: "Runs" }).getAttribute("href")).toBe(`${root}/runs`);
  expect(screen.getByRole("link", { name: "Reports" }).getAttribute("href")).toBe(`${root}/reports`);
  expect(screen.getByRole("link", { name: "Basic FIFO" }).getAttribute("href"))
    .toBe(`${root}/designs/${designId}/tasks/${"t".repeat(32)}`);
  expect(screen.getByRole("link", { name: "r".repeat(32) }).getAttribute("href"))
    .toBe(`${root}/runs/${"r".repeat(32)}?design=${designId}`);
  await waitFor(() => expect(requests.some((request) => request.startsWith(`${apiRoot}/tasks?`))).toBe(true));
});

it("preserves a selected design when it is outside the first design-list page", async () => {
  const requests: string[] = [];
  const fetchImpl = vi.fn<typeof fetch>(async (input) => {
    const url = new URL(String(input), "http://localhost");
    requests.push(`${url.pathname}${url.search}`);
    if (url.pathname === `${apiRoot}/designs`) return json({ items: [] });
    if (url.pathname === `${apiRoot}/tasks`) return json({ items: [], total: 0,
      next_cursor: null, has_more: false, complete: true,
      filters: { design_id: designId, include_archived: false, limit: 50 } });
    throw new Error(`Unexpected request: ${url.pathname}${url.search}`);
  });
  const api = createEnterpriseClient({ fetchImpl }).workspace(scope);

  render(<MemoryRouter initialEntries={[`${root}/tasks?design=${designId}`]}>
    <WorkspaceTasksPage api={api} root={root} />
  </MemoryRouter>);

  const designSelect = await screen.findByRole("combobox", { name: "Design" }) as HTMLSelectElement;
  expect(designSelect.value).toBe(designId);
  await screen.findByText("0 shown · 0 total");
  expect(screen.queryByText("No designs available")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "New task" }));
  expect(screen.getByRole("link", { name: "Continue" }).getAttribute("href"))
    .toBe(`${root}/designs/${designId}/tasks?create=1`);
  await waitFor(() => expect(requests.some((request) => request.includes(`design_id=${designId}`))).toBe(true));
});
