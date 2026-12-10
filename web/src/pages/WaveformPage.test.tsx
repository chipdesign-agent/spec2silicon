import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { Link, MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, expect, it, vi } from "vitest";
import { createEnterpriseClient } from "../api/enterprise";
import { evidenceResponse, installEvidenceBrowserApis, reportFixture, runId, scope, vcd } from "../test/reportFixtures";
import { WaveformPage } from "./WaveformPage";

beforeEach(installEvidenceBrowserApis);
const root = "/workspaces/tenant/project/main";
const url = `${root}/runs/${runId}/waveforms/simulation/waveform`;
function mount(handler: (url: string, init: RequestInit) => Response | Promise<Response>, query = "?manifest=4") {
  const fetchImpl = vi.fn<typeof fetch>(async (url, init = {}) => handler(String(url), init));
  const client = createEnterpriseClient({ fetchImpl });
  const api = client.workspace(scope);
  const result = render(<MemoryRouter initialEntries={[url + query]}><Link to={`${url}?manifest=5`}>Switch version</Link><Routes>
    <Route path={`${root}/runs/:runId/waveforms/:stageId/:artifactName`} element={<WaveformPage api={api} scope={scope} root={root} />} />
  </Routes></MemoryRouter>);
  return { fetchImpl, ...result };
}
it("requires a fixed version without probing any waveform endpoint", () => {
  const result = mount(() => { throw new Error("unexpected request"); }, "");
  expect(screen.getByRole("alert").textContent).toContain("pinned manifest");
  expect(result.fetchImpl).not.toHaveBeenCalled();
});
it("loads a verified manifest and the exact referenced VCD, preserving report context", async () => {
  const fixture = reportFixture({ waveform: true });
  const result = mount((url) => evidenceResponse(url.endsWith("/manifests/4") ? fixture.body : vcd, url.endsWith("/manifests/4") ? 4 : 2));
  await waitFor(() => expect(screen.queryByText("Loading and verifying waveform…")).toBeNull());
  expect(screen.queryByRole("alert")).toBeNull();
  expect(screen.getByRole("link", { name: "← Pinned report v4" }).getAttribute("href")).toBe(`${root}/reports/${runId}?manifest=4`);
  expect(result.fetchImpl.mock.calls.map(([value]) => String(value))).toEqual([
    `/api/v3${root}/runs/${runId}/manifests/4`, `/api/v3${root}/runs/${runId}/manifests/4/stages/simulation/artifacts/waveform`,
  ]);
});
it("refuses oversized VCD before transferring it, without pretending to offer indexed browsing", async () => {
  const fixture = reportFixture({ waveform: true });
  fixture.value.stages[0]!.publication.simulation.waveform!.size_bytes = 9 * 1024 ** 2;
  const result = mount(() => evidenceResponse(JSON.stringify(fixture.value), 4));
  expect((await screen.findByRole("alert")).textContent).toContain("Server-side waveform indexing is unavailable");
  expect(result.fetchImpl).toHaveBeenCalledOnce();
});
it("cancels an in-flight waveform and aborts old version reads on navigation", async () => {
  const fixture = reportFixture({ waveform: true });
  let signal: AbortSignal | null | undefined;
  const result = mount((url, init) => {
    if (url.endsWith("/manifests/4")) return evidenceResponse(fixture.body, 4);
    if (url.endsWith("/manifests/5")) return new Response("denied", { status: 403 });
    signal = init.signal;
    return new Response(new ReadableStream());
  });
  await waitFor(() => expect(result.fetchImpl).toHaveBeenCalledTimes(2));
  fireEvent.click(screen.getByRole("button", { name: "Cancel waveform load" }));
  expect(signal?.aborted).toBe(true);
  expect(screen.getByText("Waveform load canceled.")).toBeTruthy();
  fireEvent.click(screen.getByRole("link", { name: "Switch version" }));
  await screen.findByText("You do not have permission to read this resource.");
  expect(screen.queryByText("Waveform load canceled.")).toBeNull();
});
