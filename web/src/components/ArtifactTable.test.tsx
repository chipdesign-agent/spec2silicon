/** 产物表：kind 筛选、文本预览上限、SVG 走图片分支。 */
import { render, screen, waitFor } from "@testing-library/react";
import { fireEvent } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { ApiClient } from "../api/client";
import type { ArtifactView } from "../api/types";
import { ArtifactTable, PREVIEW_LIMIT_BYTES } from "./ArtifactTable";

function artifact(overrides: Partial<ArtifactView>): ArtifactView {
  return {
    name: "artifact",
    version: 1,
    filename: "artifact.txt",
    checksum: "sha256:0123456789abcdef",
    size_bytes: 128,
    media_type: "text/plain",
    kind: "LOG",
    uri: "artifacts/run-1/artifact.txt",
    ...overrides,
  };
}

/** 只实现预览用到的 size / slice / text，避免依赖 jsdom 的 Blob 细节。 */
function fakeBlob(size: number, text: string): Blob {
  return {
    size,
    slice: () => ({ text: async () => text }),
  } as unknown as Blob;
}

function fakeClient(blob: Blob): ApiClient {
  return {
    fetchArtifact: vi.fn(async () => ({
      blob,
      filename: "artifact.txt",
      checksum: null,
      version: null,
    })),
  } as unknown as ApiClient;
}

describe("ArtifactTable", () => {
  it("filters rows by kind", () => {
    const client = fakeClient(fakeBlob(10, "hello"));
    render(
      <ArtifactTable
        client={client}
        runId="run-1"
        artifacts={[
          artifact({ name: "log", kind: "LOG", filename: "sim.log" }),
          artifact({ name: "spec", kind: "SPEC", filename: "spec.md" }),
        ]}
      />,
    );

    expect(screen.getByText("sim.log")).toBeTruthy();
    expect(screen.getByText("spec.md")).toBeTruthy();

    fireEvent.change(screen.getByLabelText(/Kind/), { target: { value: "SPEC" } });
    expect(screen.queryByText("sim.log")).toBeNull();
    expect(screen.getByText("spec.md")).toBeTruthy();
  });

  it("warns that a preview was truncated at the size cap", async () => {
    const oversized = artifact({
      name: "wave",
      filename: "run.log",
      kind: "LOG",
      size_bytes: PREVIEW_LIMIT_BYTES * 4,
    });
    const client = fakeClient(fakeBlob(PREVIEW_LIMIT_BYTES * 4, "first bytes only"));

    render(<ArtifactTable client={client} runId="run-1" artifacts={[oversized]} />);
    fireEvent.click(screen.getByRole("button", { name: "Preview" }));

    await waitFor(() => {
      expect(screen.getByText(/Preview truncated at/)).toBeTruthy();
    });
    expect(screen.getByText("first bytes only")).toBeTruthy();
  });

  it("renders an SVG preview through an image element", async () => {
    const svg = artifact({
      name: "schematic",
      filename: "schematic.svg",
      kind: "REPORT",
      media_type: "image/svg+xml",
    });
    const client = fakeClient(new Blob(["<svg xmlns=\"http://www.w3.org/2000/svg\" />"]));

    render(<ArtifactTable client={client} runId="run-1" artifacts={[svg]} />);
    fireEvent.click(screen.getByRole("button", { name: "Preview" }));

    const image = await screen.findByAltText("Rendered preview of schematic.svg");
    expect((image as HTMLImageElement).src).toContain("blob:");
    expect(screen.queryByText(/Preview truncated at/)).toBeNull();
  });

  it("offers no preview for binary formats", () => {
    const client = fakeClient(fakeBlob(10, ""));
    render(
      <ArtifactTable
        client={client}
        runId="run-1"
        artifacts={[artifact({ filename: "wave.fst", kind: "WAVEFORM" })]}
      />,
    );

    expect(screen.queryByRole("button", { name: "Preview" })).toBeNull();
    expect(screen.getByText("no preview")).toBeTruthy();
  });
});
