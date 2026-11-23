/**
 * 波形预览：体积上限与「Download dump」。
 * 页面不提供“在服务端打开查看器”的入口，也不假装能探测本机装了什么。
 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { ApiClient, ArtifactHandle } from "../api/client";
import { triggerDownload } from "../lib/download";
import { MAX_VCD_BYTES } from "../lib/vcd";
import { WaveformPreview } from "./WaveformPreview";

vi.mock("../lib/download", () => ({ triggerDownload: vi.fn() }));

const VCD = [
  "$timescale 1ps $end",
  "$scope module top $end",
  "$var wire 1 ! clk $end",
  "$upscope $end",
  "$enddefinitions $end",
  "#0",
  "0!",
].join("\n");

const ARTIFACT: ArtifactHandle = {
  name: "waveform",
  version: 1,
  filename: "dump.vcd",
  media_type: "text/plain",
};

function makeClient(overrides: Partial<ApiClient> = {}): ApiClient {
  const base = {
    baseUrl: "http://api.test",
    hasToken: false,
    health: vi.fn(),
    designs: vi.fn(),
    createRun: vi.fn(),
    listRuns: vi.fn(),
    getRun: vi.fn(),
    listArtifacts: vi.fn(),
    fetchArtifact: vi.fn(async () => ({
      blob: new Blob([VCD]),
      filename: "dump.vcd",
      checksum: null,
      version: null,
    })),
    exportRun: vi.fn(),
  };
  return { ...base, ...overrides } as unknown as ApiClient;
}

beforeEach(() => {
  vi.mocked(triggerDownload).mockClear();
});

describe("WaveformPreview", () => {
  it("renders the parsed trace and offers the dump for download", async () => {
    render(<WaveformPreview client={makeClient()} runId="r1" artifact={ARTIFACT} />);

    expect(await screen.findByRole("img", { name: "VCD waveform" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Download dump" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: /GTKWave/ })).toBeNull();
  });

  it("downloads the dump for a viewer on the user's own machine", async () => {
    const client = makeClient();
    render(<WaveformPreview client={client} runId="r1" artifact={ARTIFACT} />);

    fireEvent.click(await screen.findByRole("button", { name: "Download dump" }));

    await waitFor(() => expect(vi.mocked(triggerDownload)).toHaveBeenCalledTimes(1));
    expect(vi.mocked(triggerDownload).mock.calls[0]?.[1]).toBe("dump.vcd");
    expect(vi.mocked(client.fetchArtifact)).toHaveBeenCalledWith("r1", ARTIFACT);
  });

  it("keeps the download available for a dump too large to render", async () => {
    const blob = new Blob([""]);
    Object.defineProperty(blob, "size", { value: MAX_VCD_BYTES + 1 });
    const client = makeClient({
      fetchArtifact: vi.fn(async () => ({
        blob,
        filename: "dump.vcd",
        checksum: null,
        version: null,
      })),
    });
    render(<WaveformPreview client={client} runId="r1" artifact={ARTIFACT} />);

    expect(await screen.findByText(/above the .* in-browser limit/)).toBeTruthy();
    const button = screen.getByRole("button", { name: "Download dump" }) as HTMLButtonElement;
    await waitFor(() => expect(button.disabled).toBe(false));
  });

  it("surfaces a download failure without claiming success", async () => {
    const client = makeClient({
      fetchArtifact: vi
        .fn()
        .mockResolvedValueOnce({
          blob: new Blob([VCD]),
          filename: "dump.vcd",
          checksum: null,
          version: null,
        })
        .mockRejectedValueOnce(new Error("artifact unavailable")),
    });
    render(<WaveformPreview client={client} runId="r1" artifact={ARTIFACT} />);

    fireEvent.click(await screen.findByRole("button", { name: "Download dump" }));

    expect(await screen.findByText("artifact unavailable")).toBeTruthy();
    expect(vi.mocked(triggerDownload)).not.toHaveBeenCalled();
  });
});
