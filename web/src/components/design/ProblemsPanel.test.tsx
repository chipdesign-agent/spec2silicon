import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { DesignDraft } from "../../api/workspace";
import { ProblemsPanel, validateDraft } from "./ProblemsPanel";

function draft(): DesignDraft {
  return { schema: 3, design_id: "design-1", base_revision_id: null, top_module: "fifo",
    entry_file: "fifo.sv", files: [{ path: "fifo.sv", role: "source", text: "module fifo; endmodule" }],
    include_dirs: ["."], parameters: {}, design_configuration: { verification_package: "fifo" } };
}

describe("ProblemsPanel", () => {
  it("does not report local checks as lint or elaboration evidence", () => {
    render(<ProblemsPanel draft={draft()} />);
    expect(screen.getByText("No local draft problems detected.")).toBeTruthy();
    expect(screen.getByText("No lint or elaboration evidence has been published for this draft.")).toBeTruthy();
  });

  it("reports unsafe, duplicate and missing entry paths without inventing tool output", () => {
    const value = draft();
    value.files.push({ path: "../fifo.sv", role: "source", text: "" }, { path: "fifo.sv", role: "source", text: "" });
    value.entry_file = "missing.sv";
    value.top_module = " ";
    expect(validateDraft(value)).toEqual(expect.arrayContaining([
      { severity: "error", message: "Top module is empty." },
      { severity: "error", message: "../fifo.sv: use a relative path without parent traversal." },
      { severity: "error", message: "fifo.sv: duplicate file path." },
      { severity: "error", message: "Entry file is not present in the draft." },
    ]));
  });
});
