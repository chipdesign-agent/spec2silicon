import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, expect, it, vi } from "vitest";
import { createEnterpriseClient } from "../../api/enterprise";
import { parseAgentTrace, type AgentTraceView, type PatchEntryView, type RepairArtifactRef } from "../../api/workspace";
import { useAbortableLoad } from "../../hooks/useAbortableLoad";
import { checksum, evidenceResponse, installEvidenceBrowserApis, runId, runView, scope } from "../../test/reportFixtures";
import { AgentRepairPanel } from "./AgentRepairPanel";

vi.mock("../CodeDiff", () => ({ default: (props: { original: string; modified: string; onError: (s: string) => void }) =>
  <div aria-label="Test Monaco diff"><pre>{props.original}</pre><pre>{props.modified}</pre>
    <button onClick={() => props.onError("unavailable")}>Simulate editor failure</button></div> }));
beforeEach(installEvidenceBrowserApis);
const root = "/workspaces/tenant/project/main";
const base = `/api/v3${root}/runs/${runId}`;
const proposalId = "e".repeat(32);
const original = "module fifo; // old\r\nendmodule\r\n";
const modified = "module fifo; // fixed\r\nendmodule\r\n";
const bundle = JSON.stringify({ schema: 1, run_id: runId, files: { "rtl/fifo.sv": modified } });
const diff = "--- a/rtl/fifo.sv\n+++ b/rtl/fifo.sv\n-old\n+fixed\n";
const trace = '{"rationale":"test fixture, not a simulation verdict"}';
const ref = (name: string, body: string): RepairArtifactRef => ({ run_id: runId, name, filename: `${name}.txt`,
  checksum: checksum(body), version: 2, size_bytes: new TextEncoder().encode(body).length });
function fixture(): AgentTraceView {
  return { run_id: runId, parent: null, debug: { run_id: runId, stage_id: "simulation", status: "PROPOSED", calls: 1,
    call_limit: 3, manifest_version: 4, reason: "", proposal_id: proposalId,
    model: { mode: "replay", model: "fixture-model", provider_id: null, provider_revision: null, config_digest: checksum("model") },
    checkpoint: { phase: "done", feedback: "" } }, entries: [{
    proposal: { schema_version: 1, proposal_id: proposalId, run_id: runId, design_id: runView.design_id,
      stage_id: "simulation", base_revision_id: runView.design_revision_id, base_pin_sha256: checksum("pin"),
      agent_config_digest: checksum("model"), state: "proposed", decision_version: 0, generation: 1, llm_calls: 1,
      created_by: "user:fixture", created_at: "2026-12-07T10:00:00Z", files: [{ path: "rtl/fifo.sv", role: "rtl",
        base_checksum: checksum(original), proposed_checksum: checksum(modified), additions: 1, deletions: 1, diff_ref: ref("diff", diff) }],
      protected_inputs: [{ path: "tb/test.py", role: "test", checksum: checksum("protected") }],
      patch_ref: ref("bundle", bundle), trace_ref: ref("trace", trace) },
    approval_deadline: "2026-12-08T10:00:00Z", proposal_checksum: checksum("proposal"), protected_checksum: checksum("protected"),
    decisions: [], lineage: null,
  }] };
}
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
function setup(options: { viewer?: boolean; canceled?: boolean; corrupt?: "bundle" | "base" | "identity" | "diff";
  refuse?: number; metadataStatus?: number; initial?: AgentTraceView; multiFile?: boolean;
  read?: (url: string, init: RequestInit) => Response | Promise<Response> | undefined } = {}) {
  let data = options.initial ?? fixture();
  const patchBundle = options.multiFile ? JSON.stringify({ schema: 1, run_id: runId,
    files: { "rtl/fifo.sv": modified, "rtl/other.sv": modified } }) : bundle;
  if (options.multiFile) {
    const p = data.entries[0]!.proposal;
    p.files.push({ ...p.files[0]!, path: "rtl/other.sv" });
    p.patch_ref = ref("bundle", patchBundle);
  }
  let metadataStatus = options.metadataStatus;
  const requests: { url: string; init: RequestInit }[] = [];
  const fetchImpl = vi.fn<typeof fetch>(async (input, init = {}) => {
    const url = String(input); requests.push({ url, init });
    if ((init.method ?? "GET") === "GET" && options.read) {
      const response = await options.read(url, init);
      if (response) return response;
    }
    if (url === "/api/v3/auth/session") return json({ csrf_token: "fixture-csrf", spaces: [] });
    if (url === base + "/agent-trace") return metadataStatus ? json({ code: "DENIED", message: "denied" }, metadataStatus) : json(data);
    if (url === `${base}/patches/${proposalId}/patch`) {
      const response = evidenceResponse(options.corrupt === "bundle" ? patchBundle + " " : patchBundle, 2);
      response.headers.set("X-Artifact-Checksum", checksum(patchBundle)); return response;
    }
    if (["rtl%2Ffifo.sv", "rtl%2Fother.sv"].some((path) => url === `${base}/patches/${proposalId}/diff?path=${path}`)) {
      return evidenceResponse(options.corrupt === "diff" ? "tampered" : diff, 2);
    }
    if (url === `${base}/patches/${proposalId}/trace`) return evidenceResponse(trace, 2);
    if (["fifo", "other"].some((name) => url.includes(`/files/rtl/${name}.sv`))) return json({ schema: 1,
      design_id: runView.design_id, path: url.includes("other.sv") ? "rtl/other.sv" : "rtl/fifo.sv", role: "source",
      revision_id: options.corrupt === "identity" ? "f".repeat(32) : runView.design_revision_id,
      text: options.corrupt === "base" ? original.replace("old", "bad") : original,
      checksum: checksum(original), size_bytes: new TextEncoder().encode(original).length, source_version: null, source_checksum: null });
    if (url.endsWith("/approve") || url.endsWith("/reject")) {
      expect(new Headers(init.headers).get("X-CSRF-Token")).toBe("fixture-csrf");
      if (options.refuse) return json({ decision: { outcome: "refused", reason_code: options.refuse === 412 ? "CAS_MISMATCH" : "RUN_CANCELED" } }, options.refuse);
      data = { ...data, entries: data.entries.map((entry) => ({ ...entry, proposal: { ...entry.proposal,
        state: url.endsWith("/approve") ? "approved" : "rejected", decision_version: 1 } })) };
      return json({ decision: { outcome: "applied" }, proposal: data.entries[0]!.proposal });
    }
    if (url === base + "/reverify") {
      const lineage = { lineage_id: "f".repeat(32), parent_run_id: runId, child_run_id: "b".repeat(32), proposal_id: proposalId,
        parent_revision_id: runView.design_revision_id, new_revision_id: "1".repeat(32), plan_version_id: "2".repeat(32), generation: 2 };
      data = { ...data, entries: data.entries.map((entry) => ({ ...entry, lineage })) };
      return json({ ...lineage, reused_existing: false }, 202);
    }
    if (url === base + "/debug") return json({}, 202);
    if (url === base + "/debug/trace") return json({ execution: data.debug, calls: [], simulation_verdict: null, requires_approval: true });
    throw new Error(`Unexpected request: ${url}`);
  });
  const client = createEnterpriseClient({ fetchImpl });
  const api = client.workspace(scope);
  const run = { ...runView, state: "FAILED", manifest: { filename: "manifest.json", checksum: checksum("manifest"), version: 4 },
    cancel_requested_at: options.canceled ? "2026-12-07T11:00:00Z" : null };
  function Harness() {
    const session = useAbortableLoad((signal) => client.session(signal), [client]);
    const metadata = useAbortableLoad((signal) => api.agentTrace(runId, signal), [api]);
    return <AgentRepairPanel api={api} client={client} scope={scope} root={root} run={run}
      stages={[{ stage_id: "simulation", kind: "simulation", state: "FAILED" }]} metadata={metadata}
      canManage={!options.viewer} loadingRun={session.loading} onRefresh={metadata.refresh} />;
  }
  const rendered = render(<MemoryRouter><Harness /></MemoryRouter>);
  return { ...rendered, requests, run, setStatus: (status: number) => { metadataStatus = status; } };
}
async function review() {
  fireEvent.click(await screen.findByRole("button", { name: "Review rtl/fifo.sv" }));
  await screen.findByText("Verified base and proposed source checksums. Read-only comparison.");
  fireEvent.click(screen.getByLabelText("I reviewed the changed RTL and protected input hashes"));
}

it("uses fixed revision bytes, explicitly approves by CAS and creates an independent child", async () => {
  const { requests, run } = setup();
  expect((await screen.findByRole("button", { name: "Approve patch" }) as HTMLButtonElement).disabled).toBe(true);
  await review();
  expect(screen.getByLabelText("Test Monaco diff").textContent).toContain(original);
  const file = requests.find((item) => item.url.includes("/files/"))!;
  expect(file.url).toBe(`/api/v3${root}/designs/${run.design_id}/files/rtl/fifo.sv?revision_id=${run.design_revision_id}`);
  fireEvent.change(screen.getByLabelText("Review comment"), { target: { value: "reviewed" } });
  fireEvent.click(screen.getByRole("button", { name: "Approve patch" }));
  fireEvent.click(screen.getByRole("button", { name: "Approve patch" }));
  const child = await screen.findByRole("button", { name: "Create verification child run" });
  const writes = requests.filter((item) => item.url.endsWith("/approve"));
  expect(writes).toHaveLength(1);
  expect(JSON.parse(String(writes[0]!.init.body))).toEqual({ expected_version: 0, comment: "reviewed" });
  expect(requests.some((item) => item.url.endsWith("/reverify"))).toBe(false);
  fireEvent.click(child);
  expect((await screen.findByRole("link", { name: `Child Run ${"b".repeat(32)}` })).getAttribute("href")).toBe(`${root}/runs/${"b".repeat(32)}`);
  expect(run.state).toBe("FAILED");
  expect(run.manifest.version).toBe(4);
});

it.each(["bundle", "base", "identity", "diff"] as const)("rejects %s corruption before showing source or enabling approval", async (corrupt) => {
  setup({ corrupt });
  fireEvent.click(await screen.findByRole("button", { name: "Review rtl/fifo.sv" }));
  await screen.findByRole("alert");
  expect(screen.queryByLabelText("Test Monaco diff")).toBeNull();
  fireEvent.click(screen.getByLabelText("I reviewed the changed RTL and protected input hashes"));
  expect((screen.getByRole("button", { name: "Approve patch" }) as HTMLButtonElement).disabled).toBe(true);
});

it("falls back to verified unified diff and renders trace as text", async () => {
  setup(); await review();
  fireEvent.click(screen.getByRole("button", { name: "Simulate editor failure" }));
  await screen.findByText(/Side-by-side editor unavailable/);
  expect(screen.getByText((_, element) => element?.tagName === "PRE" && element.textContent === diff)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Show proposal trace" }));
  await screen.findByText(trace);
  fireEvent.click(screen.getByRole("button", { name: "Show debug trace" }));
  await screen.findByText(/"simulation_verdict": null/);
});

it.each([409, 412])("shows the %s refusal reason, refreshes metadata and never retries the decision", async (refuse) => {
  const { requests } = setup({ refuse }); await review();
  fireEvent.click(screen.getByRole("button", { name: "Approve patch" }));
  await screen.findByText(new RegExp(refuse === 412 ? "CAS_MISMATCH" : "RUN_CANCELED"));
  await waitFor(() => expect(requests.filter((item) => item.url.endsWith("/agent-trace")).length).toBe(2));
  expect(requests.filter((item) => item.url.endsWith("/approve"))).toHaveLength(1);
  expect(screen.queryByRole("button", { name: "Create verification child run" })).toBeNull();
});

it("keeps viewers read-only and canceled repairs disabled", async () => {
  const first = setup({ viewer: true });
  await screen.findByText(/Your role can review evidence/);
  expect(screen.queryByRole("button", { name: "Approve patch" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Cancel repair" })).toBeNull();
  first.unmount();
  setup({ canceled: true });
  await screen.findByText(/Child runs are independent/);
  expect((screen.getByRole("button", { name: "Reject patch" }) as HTMLButtonElement).closest("fieldset")!.disabled).toBe(true);
});

it("hides stale proposal content after metadata permission revocation", async () => {
  const { setStatus } = setup();
  await screen.findByRole("button", { name: "Review rtl/fifo.sv" });
  setStatus(403);
  fireEvent.click(screen.getByRole("button", { name: "Refresh repair" }));
  await screen.findByText(/You do not have permission/);
  expect(screen.queryByRole("button", { name: "Approve patch" })).toBeNull();
  expect(screen.queryByText(fixture().entries[0]!.protected_checksum)).toBeNull();
});

it("shows empty metadata and supports the start-debug entry without inventing a proposal", async () => {
  const { requests } = setup({ initial: { run_id: runId, entries: [], debug: null, parent: null } });
  await screen.findByText("No patch proposals recorded.");
  fireEvent.click(screen.getByRole("button", { name: "Start debug" }));
  await waitFor(() => expect(requests.some((item) => item.url === base + "/debug")).toBe(true));
  expect(screen.queryByRole("button", { name: "Approve patch" })).toBeNull();
});

it("aborts pending immutable-file reads when the repair view unmounts", async () => {
  let canceled = false;
  const { unmount, requests } = setup({ read: (url, init) => url.includes("/files/")
    ? new Promise<Response>((_resolve, reject) => init.signal!.addEventListener("abort", () => {
      canceled = true; reject(new DOMException("canceled", "AbortError"));
    }, { once: true })) : undefined });
  fireEvent.click(await screen.findByRole("button", { name: "Review rtl/fifo.sv" }));
  await screen.findByText("Verifying patch bytes…");
  expect(screen.queryByLabelText("Test Monaco diff")).toBeNull();
  const reads = requests.filter((item) => item.url.includes("/files/") || item.url.includes("/patches/"));
  unmount();
  expect(canceled).toBe(true);
  expect(reads.length).toBe(3);
  expect(reads.every((item) => item.init.signal?.aborted)).toBe(true);
});

it("requires every file and invalidates a previous review when the same file is reloaded with bad bytes", async () => {
  let corrupt = false;
  setup({ multiFile: true, read: (url) => corrupt && url.includes("/files/rtl/fifo.sv")
    ? json({ schema: 1, design_id: runView.design_id, path: "rtl/fifo.sv", revision_id: runView.design_revision_id,
      text: "bad", checksum: checksum(original), size_bytes: original.length }) : undefined });
  await review();
  expect((screen.getByRole("button", { name: "Approve patch" }) as HTMLButtonElement).disabled).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Review rtl/other.sv" }));
  await screen.findByText("Verified base and proposed source checksums. Read-only comparison.");
  fireEvent.click(screen.getByLabelText("I reviewed the changed RTL and protected input hashes"));
  expect((screen.getByRole("button", { name: "Approve patch" }) as HTMLButtonElement).disabled).toBe(false);
  corrupt = true;
  fireEvent.click(screen.getByRole("button", { name: "Review rtl/fifo.sv" }));
  await screen.findByText(/Patch source checksum mismatch/);
  fireEvent.click(screen.getByLabelText("I reviewed the changed RTL and protected input hashes"));
  expect((screen.getByRole("button", { name: "Approve patch" }) as HTMLButtonElement).disabled).toBe(true);
  expect(screen.queryByLabelText("Test Monaco diff")).toBeNull();
});

it.each([401, 403, 404])("hides cached RTL and decisions when a trace download returns %s", async (status) => {
  const { requests } = setup({ read: (url) => url === `${base}/patches/${proposalId}/trace`
    ? json({ code: "DENIED", message: "denied" }, status) : undefined });
  await review();
  fireEvent.click(screen.getByRole("button", { name: "Show proposal trace" }));
  await waitFor(() => expect(screen.queryByRole("button", { name: "Approve patch" })).toBeNull());
  expect(screen.queryByLabelText("Test Monaco diff")).toBeNull();
  expect(screen.queryByText(fixture().entries[0]!.protected_checksum)).toBeNull();
  expect(requests.filter((item) => item.init.method === "POST")).toEqual([]);
});

it("links a child back to its parent run and report without changing the child's fixed inputs", async () => {
  const parentId = "b".repeat(32);
  setup({ initial: { run_id: runId, entries: [], debug: null, parent: { lineage_id: "f".repeat(32),
    parent_run_id: parentId, child_run_id: runId, proposal_id: proposalId, parent_revision_id: "9".repeat(32),
    new_revision_id: runView.design_revision_id, plan_version_id: "2".repeat(32), generation: 2 } } });
  expect((await screen.findByRole("link", { name: `Parent Run ${parentId}` })).getAttribute("href")).toBe(`${root}/runs/${parentId}`);
  expect(screen.getByRole("link", { name: "Parent report" }).getAttribute("href")).toBe(`${root}/reports/${parentId}`);
  expect(screen.getByRole("link", { name: "AI Models" }).getAttribute("href")).toBe("/settings/model?tenant=tenant");
});

it("does not display a trace whose bytes disagree with its reference", async () => {
  setup({ read: (url) => url === `${base}/patches/${proposalId}/trace` ? evidenceResponse("tampered", 2) : undefined });
  fireEvent.click(await screen.findByRole("button", { name: "Show proposal trace" }));
  await screen.findByRole("alert");
  expect(screen.queryByText("tampered")).toBeNull();
  expect(screen.queryByText(trace)).toBeNull();
});

it("validates schema, cross-run refs, traversal and decision identities before enabling repair", () => {
  expect(parseAgentTrace(fixture(), runId).entries).toHaveLength(1);
  const mutate = (change: (entry: PatchEntryView) => void) => { const value = fixture(); change(value.entries[0]!); return value; };
  for (const value of [null, {}, { ...fixture(), run_id: "f".repeat(32) },
    mutate((entry) => { entry.proposal.schema_version = 2; }),
    mutate((entry) => { entry.proposal.patch_ref.run_id = "f".repeat(32); }),
    mutate((entry) => { entry.proposal.files[0]!.path = "../escape.sv"; }),
    mutate((entry) => { entry.approval_deadline = "invalid"; }),
    mutate((entry) => { entry.proposal.protected_inputs = []; }),
    mutate((entry) => { entry.proposal.protected_inputs.push(entry.proposal.protected_inputs[0]!); }),
    mutate((entry) => { entry.proposal.generation = 0; }),
    mutate((entry) => { entry.decisions = [{ decision_id: "d".repeat(32), proposal_id: proposalId, run_id: "a".repeat(32),
      action: "approve", expected_version: 0, applied_version: 0, outcome: "applied", reason_code: "", actor: "fixture",
      comment: "", occurred_at: "2026-12-07T12:00:00Z" }]; }),
    { ...fixture(), debug: { ...fixture().debug, model: { ...fixture().debug!.model, provider_id: {} } } },
    { ...fixture(), debug: { ...fixture().debug, call_limit: 0 } },
    { ...fixture(), parent: { lineage_id: "f".repeat(32), parent_run_id: runId, child_run_id: runId, proposal_id: proposalId,
      parent_revision_id: runView.design_revision_id, new_revision_id: "1".repeat(32), plan_version_id: "2".repeat(32), generation: 2 } },
  ]) {
    expect(() => parseAgentTrace(value, runId)).toThrow(/Invalid repair identity/);
  }
});
