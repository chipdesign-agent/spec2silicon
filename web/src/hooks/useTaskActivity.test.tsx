import { renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { EnterpriseClient } from "../api/enterprise";
import { useTaskActivity } from "./useTaskActivity";

describe("task activity notifications", () => {
  beforeEach(() => localStorage.clear());

  it("marks queued work read on opening", async () => {
    const run = { run_id: "run-1", state: "QUEUED", finished_at: null as string | null };
    const api = { notifications: vi.fn(async () => ({ items: [] })),
      runs: vi.fn(async () => ({ items: [{ ...run }] })), orfsRuns: vi.fn(async () => []) };
    const client = { workspace: () => api } as unknown as EnterpriseClient;
    const scope = { tenant: "t", project: "p", workspace: "w" };
    const { result, rerender } = renderHook(({ open }) => useTaskActivity(client, scope, open),
      { initialProps: { open: false } });
    await waitFor(() => expect(result.current).toBe(true));
    rerender({ open: true });
    await waitFor(() => expect(result.current).toBe(false));
    expect(JSON.stringify(localStorage)).toContain("run:run-1:queued");
  });
});
