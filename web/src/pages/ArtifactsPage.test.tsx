/**
 * 跨 run 产物检索页：URL 状态、查询串参数、截断提示与行内链接。
 *
 * 服务端扫描窗口语义由 test_api_v2.py 覆盖；这里只验证前端没有
 * 把"最近 N 个 run 的匹配"渲染成全量结果。
 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiProvider } from "../api/provider";
import type { ArtifactSearchItem, ArtifactSearchPage } from "../api/types";
import { ArtifactsPage } from "./ArtifactsPage";

const CHECKSUM = `sha256:${"a".repeat(64)}`;

const ITEMS: readonly ArtifactSearchItem[] = [
  {
    run_id: "v2-alpha-01",
    design: "fifo",
    run_status: "PASSED",
    submitted_at: "2026-11-20T10:00:00Z",
    name: "fifo_v2_rtl",
    version: 2,
    filename: "fifo.sv",
    checksum: CHECKSUM,
    size_bytes: 2048,
    media_type: "text/x-systemverilog",
    kind: "RTL",
    uri: "artifact://v2-alpha-01/fifo_v2_rtl/v0002/fifo.sv",
  },
  {
    run_id: "v2-beta-02",
    design: "apb",
    run_status: "FAILED",
    submitted_at: "2026-11-20T09:00:00Z",
    name: "apb_v2_results",
    version: 1,
    filename: "results.xml",
    checksum: `sha256:${"b".repeat(64)}`,
    size_bytes: 512,
    media_type: "application/xml",
    kind: "RESULTS_XML",
    uri: "artifact://v2-beta-02/apb_v2_results/v0001/results.xml",
  },
];

function jsonResponse(body: unknown): Response {
  return {
    ok: true,
    status: 200,
    statusText: "OK",
    headers: new Headers({ "content-type": "application/json" }),
    json: async () => body,
    blob: async () => new Blob([]),
  } as unknown as Response;
}

/** 按 q / kind 做与服务端一致的过滤，但扫描窗口与截断由 count() 决定。 */
function stubApi(options: { total?: number; truncated?: boolean } = {}) {
  const calls: string[] = [];
  const mock = vi.fn(async (input: RequestInfo | URL) => {
    const url = new URL(String(input));
    calls.push(url.toString());
    const query = (url.searchParams.get("q") ?? "").toLowerCase();
    const kind = url.searchParams.get("kind");
    const matched = ITEMS.filter((item) => {
      if (kind && item.kind !== kind) {
        return false;
      }
      if (!query) {
        return true;
      }
      return [item.name, item.filename, item.checksum].some((value) =>
        value.toLowerCase().includes(query),
      );
    });
    const body: ArtifactSearchPage = {
      items: matched,
      total: options.total ?? matched.length,
      scanned_runs: 2,
      scanned_limit: 50,
      truncated: options.truncated ?? false,
    };
    return jsonResponse(body);
  });
  vi.stubGlobal("fetch", mock);
  return calls;
}

function LocationProbe() {
  const location = useLocation();
  return <div data-testid="location">{location.search}</div>;
}

function renderPage(initial = "/artifacts") {
  return render(
    <ApiProvider>
      <MemoryRouter initialEntries={[initial]}>
        <ArtifactsPage />
        <LocationProbe />
      </MemoryRouter>
    </ApiProvider>,
  );
}

function currentParams(): URLSearchParams {
  return new URLSearchParams(screen.getByTestId("location").textContent ?? "");
}

describe("ArtifactsPage", () => {
  beforeEach(() => {
    vi.unstubAllGlobals();
  });

  it("lists matches with run links and metadata", async () => {
    stubApi();
    renderPage();

    expect(await screen.findByText("fifo_v2_rtl")).toBeTruthy();
    expect(screen.getByText("apb_v2_results")).toBeTruthy();
    expect(screen.getByText(/2 matches in the newest 2 runs/)).toBeTruthy();
    expect(screen.getByText("2.0 KiB")).toBeTruthy();

    const link = screen.getByText("fifo_v2_rtl").closest("a") as HTMLAnchorElement;
    expect(link.getAttribute("href")).toBe("/runs/v2-alpha-01?tab=artifacts");
    expect(screen.getByText("FAILED")).toBeTruthy();
  });

  it("moves the query into the URL and refetches with it", async () => {
    const calls = stubApi();
    renderPage();
    await screen.findByText("fifo_v2_rtl");

    fireEvent.change(screen.getByLabelText("Search artifacts"), { target: { value: "results" } });
    fireEvent.click(screen.getByRole("button", { name: "Search" }));

    expect(currentParams().get("q")).toBe("results");
    expect(await screen.findByText("apb_v2_results")).toBeTruthy();
    expect(screen.queryByText("fifo_v2_rtl")).toBeNull();
    await waitFor(() => expect(calls.at(-1)).toContain("q=results"));
  });

  it("passes the kind filter to the service and mirrors it in the URL", async () => {
    const calls = stubApi();
    renderPage();
    await screen.findByText("fifo_v2_rtl");

    fireEvent.change(screen.getByLabelText("Kind"), { target: { value: "RTL" } });

    expect(currentParams().get("kind")).toBe("RTL");
    expect(await screen.findByText("fifo_v2_rtl")).toBeTruthy();
    expect(screen.queryByText("apb_v2_results")).toBeNull();
    await waitFor(() => expect(calls.at(-1)).toContain("kind=RTL"));
  });

  it("labels a truncated result instead of implying it is complete", async () => {
    stubApi({ total: 40, truncated: true });
    renderPage();

    expect(await screen.findByText(/Partial result/)).toBeTruthy();
    expect(screen.getByText(/showing 2 of 40 matches/)).toBeTruthy();
  });

  it("clears filters back to an empty query", async () => {
    stubApi();
    renderPage("/artifacts?q=rtl&kind=RTL");
    expect(await screen.findByText("fifo_v2_rtl")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));

    expect(currentParams().get("q")).toBeNull();
    expect(currentParams().get("kind")).toBeNull();
    expect(await screen.findByText("apb_v2_results")).toBeTruthy();
  });
});
