/** 提交页：联动规则必须在客户端就被阻断，并给出可读原因。 */
import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiProvider } from "../api/provider";
import type { DesignView } from "../api/types";
import { MAX_INLINE_RTL_BYTES, initialForm, validateForm } from "../lib/options";
import { NewRunPage } from "./NewRunPage";

function designFixture(): DesignView {
  return {
    design: "fifo",
    top: "fifo",
    level: "L1",
    ports: [{ name: "clk", direction: "input", width: 1 }],
    parameters: [{ name: "DEPTH", value: 8 }],
    clocks: [
      {
        name: "main",
        clock: "clk",
        edge: "posedge",
        reset: "rst_n",
        reset_active: 0,
        reset_timing: "asynchronous",
      },
    ],
    visible_tests: 3,
    hidden_tests: 5,
    formal_tasks: [
      { name: "task_a", mode: "bmc", depth: 20 },
      { name: "task_b", mode: "bmc", depth: 20 },
      { name: "task_c", mode: "prove", depth: 30 },
      { name: "task_d", mode: "cover", depth: 10 },
    ],
    verification_package: "legacy",
    visible_suites: [{ module: "fifo_tb", visibility: "visible", expected_tests: 3 }],
    hidden_suite_present: true,
    scene_matrix_present: false,
  };
}

function stubDesigns() {
  const mock = vi.fn(
    async () =>
      ({
        ok: true,
        status: 200,
        statusText: "",
        headers: new Headers({ "content-type": "application/json" }),
        json: async () => ({ items: [designFixture()], total: 1 }),
        blob: async () => new Blob([]),
      }) as unknown as Response,
  );
  vi.stubGlobal("fetch", mock);
  return mock;
}

function renderPage() {
  return render(
    <ApiProvider>
      <MemoryRouter>
        <NewRunPage />
      </MemoryRouter>
    </ApiProvider>,
  );
}

function checkbox(name: RegExp | string): HTMLInputElement {
  return screen.getByRole("checkbox", { name }) as HTMLInputElement;
}

describe("NewRunPage", () => {
  beforeEach(() => {
    stubDesigns();
  });

  it("keeps schematic and backend disabled until synth is enabled", async () => {
    renderPage();
    fireEvent.click(screen.getByRole("button", { name: "Show" }));

    expect(checkbox("schematic").disabled).toBe(true);
    expect(checkbox(/backend/).disabled).toBe(true);
    expect(checkbox("synth").disabled).toBe(false);

    fireEvent.click(checkbox("synth"));
    expect(checkbox("schematic").disabled).toBe(false);
    expect(checkbox(/backend/).disabled).toBe(false);

    // 校验层给出的是同一条可读原因，而不是一句 "invalid".
    const errors = validateForm({ ...initialForm(), schematic: true }, designFixture());
    expect(errors).toContain("Schematic requires synthesis: enable Synth first.");
  });

  it("reports inline RTL above the 64 KiB limit", async () => {
    renderPage();
    fireEvent.click(screen.getByRole("radio", { name: "inline" }));

    const textarea = screen.getByRole("textbox", { name: "Inline RTL" });
    fireEvent.change(textarea, { target: { value: "x".repeat(MAX_INLINE_RTL_BYTES + 1) } });

    expect(screen.getByText(/the limit is 65536 bytes \(64 KiB\)/)).toBeTruthy();
  });

  it("stops at three formal tasks", async () => {
    renderPage();
    fireEvent.click(screen.getByRole("button", { name: "Show" }));

    await screen.findByRole("checkbox", { name: /task_a/ });
    fireEvent.click(checkbox(/task_a/));
    fireEvent.click(checkbox(/task_b/));
    fireEvent.click(checkbox(/task_c/));

    expect(checkbox(/task_d/).disabled).toBe(true);
    expect(checkbox(/task_a/).disabled).toBe(false);
  });
});
