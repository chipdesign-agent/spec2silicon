/** 企业接线夹具仅用于授权边界、事件和资源展示测试，不产生仿真证据。 */
import { render, renderHook, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { ApiError } from "../api/client";
import type { EnterpriseClient, ExecutionViewV3, JobViewV3, RunEventV3, SpaceRefV3 } from "../api/enterprise";
import { useRunEvents } from "../hooks/useRunEvents";
import { EnterpriseRunPanel } from "./EnterpriseRunPanel";
import { ResourcePanel } from "./ResourcePanel";

const space = { tenant: "tenant", project: "project", workspace: "workspace" };
const base = "base-run";
const job = { job_id: "a".repeat(32), ...space, state: "FINISHED", outcome: "BLOCKED",
  reason: "Native evidence not available", base_run_id: base, attempt: 1,
  approved: { cpus: 2, memory_mib: 2048, timeout_s: 300 } } as JobViewV3;
const execution = { execution_id: "b".repeat(32), job_id: job.job_id, attempt: 1,
  state: "EXITED", approved_cpus: 2, approved_memory_mib: 2048, observed_cpus: null,
  observed_memory_mib: null, exit_code: null, failure_class: null, oom_killed: null,
  image_id: "sha256:" + "f".repeat(64), image_reference: "not-a-display-value",
  log_available: false, started_at: null } as ExecutionViewV3;
function clientFor(jobs: JobViewV3[] = [job]) {
  return {
    session: vi.fn(async () => ({ subject: "user", spaces: [{ ...space, role: "developer" }], roles: [] })),
    jobs: vi.fn(async () => ({ items: jobs, total: jobs.length })),
    job: vi.fn(async () => job),
    jobExecutions: vi.fn(async () => [execution]),
    runEventsPage: vi.fn(async (_space: SpaceRefV3, runId: string) => ({ run_id: runId, items: [], latest_seq: 0 })),
    executionMetrics: vi.fn(async () => ({ execution, samples: [], highest_cpu_percent: null,
      highest_memory_mib: null, peak_basis: "sampled" })),
  } as unknown as EnterpriseClient;
}
function mount(client: EnterpriseClient, runId?: string) {
  return render(<MemoryRouter><EnterpriseRunPanel client={client} runId={runId} requestedProfile="medium" /></MemoryRouter>);
}

describe("managed console observation", () => {
  it("shows only authorized queue records and the requested profile", async () => {
    const client = clientFor([{ ...job, state: "QUEUED", reason: "Quota occupied" }]);
    mount(client);
    expect(await screen.findByText(/Quota occupied/)).toBeTruthy();
    expect(screen.getByText(/Requested workflow profile: medium/)).toBeTruthy();
    expect(client.jobs).toHaveBeenCalledWith(space, 200, expect.any(AbortSignal));
    expect(client.runEventsPage).not.toHaveBeenCalled();
  });
  it("does not infer enterprise execution from availability or unrelated jobs", async () => {
    const client = clientFor();
    mount(client, "unrelated-run");
    expect(await screen.findByText(/No related job/)).toBeTruthy();
    expect(client.jobExecutions).not.toHaveBeenCalled();
    expect(client.executionMetrics).not.toHaveBeenCalled();
    expect(client.runEventsPage).not.toHaveBeenCalled();
  });
  it("uses recorded linkage and execution ID, without replacing workflow evidence", async () => {
    const client = clientFor();
    mount(client, base);
    expect(await screen.findByText(/Approved for this job: 2 CPU/)).toBeTruthy();
    await waitFor(() => expect(client.executionMetrics).toHaveBeenCalledWith(space, execution.execution_id, expect.any(AbortSignal)));
    expect(screen.getByText(/Their results do not replace/)).toBeTruthy();
    await waitFor(() => expect(client.runEventsPage).toHaveBeenCalledWith(space, execution.execution_id, 0, undefined, expect.any(AbortSignal)));
    expect(document.body.textContent).not.toMatch(/unknown|sha256:|f{64}/i);
  });
  it("never queries jobs before authentication succeeds", async () => {
    const client = clientFor();
    vi.mocked(client.session).mockRejectedValue(new ApiError(401, "UNAUTHORIZED", "Sign in required", null));
    mount(client, base);
    expect(await screen.findByText(/An enterprise session is required/)).toBeTruthy();
    expect(client.jobs).not.toHaveBeenCalled();
  });
  it("preserves missing observed resources instead of filling zero or defaults", () => {
    render(<ResourcePanel metrics={{ execution, samples: [], highest_cpu_percent: null,
      highest_memory_mib: null, peak_basis: "sampled" }} />);
    expect(screen.getAllByText(/Not recorded/).length).toBeGreaterThan(0);
    expect(document.body.textContent).not.toMatch(/unknown|sha256:|f{64}/i);
    expect(screen.getByText(/discrete samples, not kernel peaks/)).toBeTruthy();
  });
  it("resets sequence and terminal state when the stream identity changes", async () => {
    const client = clientFor();
    vi.mocked(client.runEventsPage).mockImplementation(async (_space, runId, after) => ({ run_id: runId,
      items: [{ run_id: runId, seq: runId === "first" ? 99 : 1, kind: "job_finished",
        payload: {}, job_id: null, created_at: "" } as RunEventV3].filter((event) => event.seq > (after ?? 0)), latest_seq: 0 }));
    const { result, rerender } = renderHook(({ runId }) => useRunEvents(client, space, runId, { terminal: true }),
      { initialProps: { runId: "first" } });
    await waitFor(() => expect(result.current.latestSeq).toBe(99));
    rerender({ runId: "second" });
    await waitFor(() => expect(result.current.latestSeq).toBe(1));
    expect(result.current.events.map((event) => event.run_id)).toEqual(["second"]);
  });
});
