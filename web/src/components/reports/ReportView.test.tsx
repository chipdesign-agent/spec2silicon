import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, expect, it, vi } from "vitest";
import { createEnterpriseClient } from "../../api/enterprise";
import { evidenceResponse, installEvidenceBrowserApis, reportFixture, runId, scope, xml } from "../../test/reportFixtures";
import { ReportView } from "./ReportView";
import { ReportComparison } from "./ReportComparison";
import { ExecutionLogPanel } from "./ExecutionLogPanel";
import { ReportsList } from "./ReportsList";

beforeEach(installEvidenceBrowserApis);
const root = "/workspaces/tenant/project/main";
const base = `/api/v3${root}/runs/${runId}/manifests/4`;
function mount(handler?: (url: string, init: RequestInit) => Response | Promise<Response>, fixture = reportFixture()) {
  const fetchImpl = vi.fn<typeof fetch>(async (input, init = {}) => {
    if (handler) return handler(String(input), init);
    if (String(input) === base) return evidenceResponse(fixture.body, 4);
    return evidenceResponse(xml, 2);
  });
  const client = createEnterpriseClient({ fetchImpl });
  const result = render(<MemoryRouter><ReportView api={client.workspace(scope)} client={client} scope={scope} root={root}
    id={runId} detail={{ run: fixture.run, stages: [], workflow: { workflow_id: "simulation", version: 1, stages: [], edges: [] } }}
    pinnedVersion={4} canManage={false} report onRefresh={vi.fn()} /></MemoryRouter>);
  return { fetchImpl, ...result };
}
it("renders parsed testcase status from verified bytes with native receipt downloads", async () => {
  mount();
  fireEvent.click(await screen.findByRole("button", { name: "View results.xml" }));
  expect(await screen.findByRole("cell", { name: "reset" })).toBeTruthy();
  expect(screen.getByRole("table", { name: "Checksum-verified XML testcases" }).textContent).toContain("PASSED");
  expect(screen.getByRole("button", { name: "Download inputs.json" })).toBeTruthy();
  fireEvent.change(screen.getByLabelText("Testcase status"), { target: { value: "FAILED" } });
  expect(screen.getByText("No matching testcases.")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Cancel run" })).toBeNull();
});
it("rejects tampered XML bytes even when the response repeats the expected checksum", async () => {
  const fixture = reportFixture();
  mount((url) => url === base ? evidenceResponse(fixture.body, 4) : new Response("damaged", { headers: {
    "X-Artifact-Checksum": fixture.value.stages[0]!.publication.simulation.result.checksum, "X-Artifact-Version": "2",
  } }));
  fireEvent.click(await screen.findByRole("button", { name: "View results.xml" }));
  expect(await screen.findByRole("alert")).toBeTruthy();
  expect(screen.queryByRole("table", { name: "Checksum-verified XML testcases" })).toBeNull();
});
it("keeps unsupported manifest schemas unavailable instead of rendering partial guessed data", async () => {
  const fixture = reportFixture();
  const body = JSON.stringify({ ...fixture.value, schema_version: 19 });
  fixture.run.manifest.checksum = evidenceResponse(body, 4).headers.get("X-Artifact-Checksum")!;
  mount(() => evidenceResponse(body, 4), fixture);
  expect(await screen.findByRole("alert")).toHaveProperty("textContent", "Unsupported manifest schema version.");
  expect(screen.queryByRole("button", { name: "View results.xml" })).toBeNull();
});
it("cancels an artifact download and aborts requests on unmount", async () => {
  const fixture = reportFixture();
  const cancel = vi.fn();
  let signal: AbortSignal | null | undefined;
  const result = mount((url, init) => {
    if (url === base) return evidenceResponse(fixture.body, 4);
    signal = init.signal;
    return new Response(new ReadableStream({ cancel }));
  });
  fireEvent.click(await screen.findByRole("button", { name: "View results.xml" }));
  fireEvent.click(await screen.findByRole("button", { name: "Cancel download" }));
  await waitFor(() => expect(signal?.aborted).toBe(true));
  expect(screen.queryByRole("table", { name: "Checksum-verified XML testcases" })).toBeNull();
  result.unmount();
});
it("compares pinned manifests read-only and keeps absent metrics unknown", async () => {
  const left = reportFixture();
  const right = reportFixture({ id: "b".repeat(32), state: "FAILED", counts: { tests: 1, failures: 1, skipped: 0 } });
  const requests: string[] = [];
  const client = createEnterpriseClient({ fetchImpl: vi.fn<typeof fetch>(async (url, init) => {
    expect(init?.method ?? "GET").toBe("GET"); requests.push(String(url));
    return evidenceResponse(String(url).includes(runId) ? left.body : right.body, 4);
  }) });
  render(<MemoryRouter><ReportComparison api={client.workspace(scope)} runs={[left.run, right.run]} root={root} /></MemoryRouter>);
  fireEvent.click(screen.getByText("Compare pinned reports"));
  fireEvent.change(screen.getByLabelText("Left report"), { target: { value: runId } });
  fireEvent.change(screen.getByLabelText("Right report"), { target: { value: right.run.run_id } });
  fireEvent.click(screen.getByRole("button", { name: "Compare evidence" }));
  const table = await screen.findByRole("table", { name: "Pinned manifest facts" });
  expect(table.textContent).toContain("simulation / failures");
  expect(screen.getByText(/Comparability is not certified/)).toBeTruthy();
  fireEvent.click(screen.getByLabelText("Differences only"));
  expect(within(table).queryByText("Snapshot")).toBeNull();
  expect(requests).toHaveLength(2);
  expect(requests.every((url) => url.endsWith("/manifests/4"))).toBe(true);
});
it("filters report rows locally without changing the fixed manifest links", () => {
  const a = reportFixture(), b = reportFixture({ id: "b".repeat(32), state: "FAILED" });
  render(<MemoryRouter><ReportsList runs={[a.run, b.run]} recentResults={[]} designs={[]} root={root} /></MemoryRouter>);
  fireEvent.change(screen.getByLabelText("Report run state"), { target: { value: "FAILED" } });
  expect(screen.queryByRole("link", { name: runId })).toBeNull();
  expect(screen.getByRole("link", { name: "Manifest v4" }).getAttribute("href")).toContain(`${b.run.run_id}?manifest=4`);
  fireEvent.change(screen.getByLabelText("Search reports"), { target: { value: "absent" } });
  expect(screen.getByRole("heading", { name: "No matching reports" })).toBeTruthy();
});
it("labels truncated logs truthfully, renders markup as text, and supports line filtering", async () => {
  const client = createEnterpriseClient({ fetchImpl: vi.fn<typeof fetch>(async () => new Response("line one\n<script>unsafe</script>", { headers: {
    "X-Log-Truncated": "true", "X-Log-Bytes": "32", "X-Log-Ref": "execution/log.txt",
  } })) });
  const { container } = render(<ExecutionLogPanel client={client} scope={scope} executionId="execution" active={false} />);
  const log = await screen.findByLabelText("Execution log");
  expect(screen.getByText(/Truncated prefix/)).toBeTruthy();
  expect(container.querySelector("script")).toBeNull();
  fireEvent.change(screen.getByLabelText("Filter log lines"), { target: { value: "one" } });
  expect(log.textContent).toBe("line one");
});
