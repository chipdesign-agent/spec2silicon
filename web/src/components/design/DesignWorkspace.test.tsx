import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";

import type { DesignDetail } from "../../api/workspace";
import { DesignWorkspace } from "./DesignWorkspace";

const design = {
  design_id: "design-1", design_key: "fifo", display_name: "FIFO", top_module: "fifo",
  head_revision_id: "revision-1", head_seq: 1, draft_version: 2, head: null,
} as DesignDetail;

function Location() {
  const location = useLocation();
  return <output aria-label="Location">{location.pathname}{location.search}</output>;
}

function mount(suffix = "") {
  const onSave = vi.fn();
  const onCommit = vi.fn();
  render(<MemoryRouter initialEntries={[`/designs/design-1/canvas${suffix}`]}>
    <DesignWorkspace design={design} root="/workspaces/t/p/w" savedVersion={2} dirty={false}
      canManage busy={false} conflict={false} onSave={onSave} onCommit={onCommit}
      designPanel={<p>Design panel</p>} revisionsPanel={<p>Revisions panel</p>}
      verificationPanel={<p>Verification panel</p>} runsPanel={<p>Runs panel</p>} />
    <Location />
  </MemoryRouter>);
  return { onSave, onCommit };
}

describe("DesignWorkspace", () => {
  it("mounts side panels on demand and preserves other query parameters", () => {
    mount("?task=task-1&plan=plan-1&tab=design");
    expect(screen.getByText("Design panel")).toBeTruthy();
    expect(screen.queryByText("Runs panel")).toBeNull();
    expect(screen.queryByText("Verification panel")).toBeNull();

    fireEvent.click(screen.getByRole("tab", { name: "Runs" }));
    expect(screen.getByText("Runs panel")).toBeTruthy();
    expect(screen.getByLabelText("Location").textContent).toContain("task=task-1&plan=plan-1&tab=runs");
    fireEvent.click(screen.getByRole("tab", { name: "Design" }));
    fireEvent.click(screen.getByRole("tab", { name: "Runs" }));
    expect(screen.getAllByText("Runs panel")).toHaveLength(1);
  });

  it("supports keyboard tab navigation and explicit save/commit actions", () => {
    const { onSave, onCommit } = mount();
    fireEvent.keyDown(screen.getByRole("tab", { name: "Design" }), { key: "ArrowRight" });
    expect(screen.getByRole("tab", { name: "Revisions" }).getAttribute("aria-selected")).toBe("true");
    expect(document.activeElement).toBe(screen.getByRole("tab", { name: "Revisions" }));
    fireEvent.click(screen.getByRole("button", { name: "Commit revision" }));
    expect(onCommit).toHaveBeenCalledTimes(1);
    expect(onSave).not.toHaveBeenCalled();
  });

  it("opens the fixed verification context directly from task and plan links", () => {
    mount("?task=task-1&plan=plan-1");
    expect(screen.getByRole("tab", { name: "Verification" }).getAttribute("aria-selected")).toBe("true");
    expect(screen.getByText("Verification panel")).toBeTruthy();
  });
});
