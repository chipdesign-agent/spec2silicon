import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import type { WorkspaceClient } from "../../api/workspace";
import { I18nProvider } from "../../i18n/I18nContext";
import { PhysicalEvidenceAttachments } from "./PhysicalEvidenceAttachments";

it("uploads a categorized report to the selected run and displays its provenance", async () => {
  const item = { id: "abc", category: "ir_em", source: "tool_estimate", filename: "rail.rpt",
    conditions: "SS", checksum: "sha256:abc", size_bytes: 10, version: 1, created_at: "2026-12-15T00:00:00Z" };
  const upload = vi.fn().mockResolvedValue(item);
  const api = { physicalAttachments: vi.fn().mockResolvedValue([]), uploadPhysicalAttachment: upload } as unknown as WorkspaceClient;
  render(<I18nProvider initialLang="en"><PhysicalEvidenceAttachments api={api} designId="d1" runId="r1" /></I18nProvider>);
  fireEvent.click(screen.getByRole("button", { name: "Attach report" }));
  fireEvent.change(screen.getByLabelText("Analysis type"), { target: { value: "ir_em" } });
  fireEvent.change(screen.getByLabelText("Conditions / corner"), { target: { value: "SS" } });
  const file = new File(["voltage report"], "rail.rpt");
  fireEvent.change(screen.getByLabelText("Attach report", { selector: "input" }), { target: { files: [file] } });
  fireEvent.click(screen.getByRole("button", { name: "Upload to this run" }));
  expect(await screen.findByText("rail.rpt")).toBeTruthy();
  expect(upload).toHaveBeenCalledWith("d1", "r1", file, "ir_em", "tool_estimate", "SS");
});
