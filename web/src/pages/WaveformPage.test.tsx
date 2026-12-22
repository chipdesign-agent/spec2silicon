import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { Link, MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, expect, it, vi } from "vitest";
import { createEnterpriseClient } from "../api/enterprise";
import { evidenceResponse, installEvidenceBrowserApis, jsonResponse, reportFixture, runId, scope, serverWaveformIndex, serverWaveformWindow, vcd } from "../test/reportFixtures";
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
it("refuses oversized VCD before transferring it and points at the server-indexed mode", async () => {
  const fixture = reportFixture({ waveform: true });
  fixture.value.stages[0]!.publication.simulation.waveform!.size_bytes = 9 * 1024 ** 2;
  const result = mount(() => evidenceResponse(JSON.stringify(fixture.value), 4));
  expect((await screen.findByRole("alert")).textContent).toContain("exceeds the 8 MiB local preview limit");
  expect(result.fetchImpl).toHaveBeenCalledOnce();
  expect(screen.getByRole("link", { name: "Switch to server-indexed browsing" }).getAttribute("href")).toBe(`${url}?manifest=4&mode=index`);
});
it("browses a large dump through the server index without downloading any dump byte", async () => {
  const result = mount((request) => {
    const path = request.split("?")[0] ?? request;
    if (path.endsWith("/waveform/window")) return jsonResponse(serverWaveformWindow);
    if (path.endsWith("/waveform")) return jsonResponse(serverWaveformIndex);
    throw new Error(`unexpected request: ${request}`);
  }, "?manifest=4&mode=index");
  const table = await screen.findByRole("table", { name: "Indexed signals (paths, not identifiers)" });
  expect(table.textContent).toContain("fifo.clk");
  expect(screen.getByText("Switch to local VCD preview")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Sample 1 selected signals" }));
  expect((await screen.findByRole("table", { name: "Change points in the window" })).textContent).toContain("0!");
  expect(await screen.findByText(/2 of 2 changes in/)).toBeTruthy();
  // 索引模式不得拉 dump：所有请求都只能是报告投影端点。
  const requested = result.fetchImpl.mock.calls.map(([value]) => String(value));
  expect(requested.every((value) => value.includes(`/reports/${runId}/waveform`))).toBe(true);
  expect(requested.filter((value) => (value.split("?")[0] ?? "").endsWith("/waveform"))).toHaveLength(1);
});

it("preselects only an exact waveform signal path from a pinned link", async () => {
  const clk = serverWaveformIndex.payload.signals[0]!;
  mount(() => jsonResponse({ ...serverWaveformIndex, payload: { ...serverWaveformIndex.payload,
    signals: [clk, { ...clk, symbol: "x", path: "other.fifo.clk" }],
  } }), "?manifest=4&mode=index&signal=other.fifo.clk");
  expect((await screen.findByLabelText<HTMLInputElement>("Sample other.fifo.clk")).checked).toBe(true);
  expect(screen.getByLabelText<HTMLInputElement>("Sample fifo.clk").checked).toBe(false);
  expect(screen.getByRole("link", { name: "Switch to local VCD preview" }).getAttribute("href"))
    .toBe(`${url}?manifest=4&signal=other.fifo.clk`);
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
