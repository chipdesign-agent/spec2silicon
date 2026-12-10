/**
 * 图 → RTL 候选面板：映射规则（哪些块进入请求）与"只产出候选"的边界。
 * 真实生成能力由后端测试覆盖，这里只锁前端契约，不发任何网络请求。
 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { DiagramGeneration, WorkspaceClient } from "../api/workspace";
import { docFromLegacy } from "../lib/blockdiagram/doc";
import type { DesignGraph } from "../lib/rtlDesign";
import { buildGenerationPayload, GenerateRtlPanel } from "./GenerateRtlPanel";

const GRAPH: DesignGraph = {
  schema: 1,
  design: "fifo",
  modules: [
    {
      id: "d", name: "din", kind: "io", x: 0, y: 0, width: 8, io_direction: "input",
      ports: [{ id: "p1", name: "din", direction: "output", width: 8 }],
    },
    {
      id: "q", name: "dout", kind: "io", x: 200, y: 0, width: 8, io_direction: "output",
      ports: [{ id: "p2", name: "dout", direction: "input", width: 8 }],
    },
    {
      id: "r", name: "state", kind: "register", x: 100, y: 0, width: 8,
      ports: [
        { id: "p3", name: "d", direction: "input", width: 8 },
        { id: "p4", name: "q", direction: "output", width: 8 },
      ],
    },
    // 没有端口的块无法描述行为：必须被略过，而不是让后端判成坏图。
    { id: "z", name: "scratch", kind: "logic", x: 300, y: 0, width: 1, ports: [] },
  ],
  nets: [
    { id: "n1", from_module: "d", from_port: "p1", to_module: "r", to_port: "p3" },
    { id: "n2", from_module: "r", from_port: "p4", to_module: "z", to_port: "p0" },
  ],
};

const GENERATED: DiagramGeneration = {
  generated: true,
  design_key: "fifo",
  top_module: "fifo",
  files: [{ path: "fifo.sv", role: "source", text: "module fifo; endmodule\n" }],
  ports: [
    { id: "d", name: "din", direction: "input", width: 8 },
    { id: "q", name: "dout", direction: "output", width: 8 },
  ],
  checks: ["top module fifo", "ports match 2 pins"],
  warnings: ["width of din is symbolic"],
  rationale: "candidate",
  provenance: "fake-provider",
  model: "fake-model",
  mode: "replay",
  spec_source: "registry",
  spec_digest: "sha256:" + "0".repeat(64),
  attempts: 1,
  disclaimer: "Generated RTL is a candidate; it is not a simulation result.",
};

function fakeApi(generate: WorkspaceClient["generate"]): WorkspaceClient {
  return { generate } as unknown as WorkspaceClient;
}

describe("buildGenerationPayload", () => {
  it("maps the scope into the request shape and drops port-less blocks", () => {
    const built = buildGenerationPayload(GRAPH, { designKey: "fifo", topModule: "fifo", requirement: "8-bit FIFO" });
    if (!built.ok) throw new Error(built.reason);

    expect(built.skipped).toBe(1);
    expect(built.payload.blocks.map((block) => block.id)).toEqual(["d", "q", "r"]);
    expect(built.payload.blocks[0]?.io_direction).toBe("input");
    expect(built.payload.blocks[2]?.io_direction).toBeNull();
    // 连到被略过块的连线必须一起消失，否则后端会报 net-broken。
    expect(built.payload.nets).toEqual([
      { from_module: "d", from_port: "p1", to_module: "r", to_port: "p3" },
    ]);
    expect(built.payload).toMatchObject({ design_key: "fifo", top_module: "fifo", requirement: "8-bit FIFO" });
  });

  it("refuses an io block without a top-level direction instead of guessing", () => {
    const graph: DesignGraph = {
      schema: 1,
      design: "fifo",
      modules: [{ id: "d", name: "din", kind: "io", x: 0, y: 0, width: 8, ports: [
        { id: "p1", name: "din", direction: "output", width: 8 },
      ] }],
      nets: [],
    };
    const built = buildGenerationPayload(graph, { designKey: "fifo", topModule: "fifo", requirement: "8-bit FIFO" });
    expect(built).toEqual({ ok: false, reason: "Set the top-level direction for: din." });
  });

  it("reports a missing or port-less diagram", () => {
    expect(buildGenerationPayload(null, { designKey: "fifo", topModule: "fifo", requirement: "8-bit FIFO" }))
      .toEqual({ ok: false, reason: "The draft has no readable block diagram." });
  });
});

describe("GenerateRtlPanel", () => {
  function mount(api: WorkspaceClient, onApply = vi.fn()) {
    const diagram = docFromLegacy(GRAPH) as unknown as Record<string, unknown>;
    render(
      <GenerateRtlPanel api={api} designId="d1" designKey="fifo" topModule="fifo" draftTopModule="fifo"
        existingPaths={["fifo.sv"]} diagram={diagram} disabled={false} onApply={onApply} />,
    );
    return onApply;
  }

  const button = () => screen.getByRole("button", { name: /Generate/ }) as HTMLButtonElement;
  const requirement = () => screen.getByLabelText("Requirement") as HTMLTextAreaElement;

  it("keeps generation disabled until the requirement is long enough", () => {
    const generate = vi.fn();
    mount(fakeApi(generate));
    expect(button().disabled).toBe(true);
    fireEvent.change(requirement(), { target: { value: "short" } });
    expect(button().disabled).toBe(true);
    fireEvent.change(requirement(), { target: { value: "8-bit FIFO with sync reset" } });
    expect(button().disabled).toBe(false);
  });

  it("shows the candidate and applies it without claiming a result", async () => {
    const generate = vi.fn(async () => GENERATED);
    const onApply = mount(fakeApi(generate));

    fireEvent.change(requirement(), { target: { value: "8-bit FIFO with sync reset" } });
    fireEvent.click(button());

    expect(await screen.findByText(/specification from registry/)).toBeTruthy();
    expect(screen.getByText("ports match 2 pins")).toBeTruthy();
    expect(screen.getByText("width of din is symbolic")).toBeTruthy();
    expect(screen.getByText(/it is not a simulation result/)).toBeTruthy();
    expect(generate).toHaveBeenCalledWith("d1", expect.objectContaining({ design_key: "fifo", top_module: "fifo" }));

    fireEvent.click(screen.getByRole("button", { name: "Apply to draft files" }));
    expect(onApply).toHaveBeenCalledWith(GENERATED);
  });

  it("surfaces a rejection and keeps the previous candidate untouched", async () => {
    const generate = vi.fn(async () => {
      throw new Error("LLM_UNAVAILABLE (503)");
    });
    mount(fakeApi(generate));

    fireEvent.change(requirement(), { target: { value: "8-bit FIFO with sync reset" } });
    fireEvent.click(button());

    expect(await screen.findByRole("alert")).toHaveProperty("textContent", "LLM_UNAVAILABLE (503)");
    await waitFor(() => expect(screen.queryByRole("button", { name: "Apply to draft files" })).toBeNull());
  });
});
