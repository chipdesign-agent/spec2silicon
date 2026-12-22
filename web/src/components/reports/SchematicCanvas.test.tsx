import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { SchematicCanvas } from "./SchematicCanvas";

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function mount() {
  vi.stubGlobal("URL", { createObjectURL: () => "blob:schematic", revokeObjectURL: vi.fn() });
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(900);
  vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(540);
  const blob = new Blob([], { type: "image/svg+xml" });
  render(<SchematicCanvas blob={blob} />);
  const img = screen.getByAltText<HTMLImageElement>("Published netlist schematic");
  Object.defineProperties(img, {
    naturalWidth: { value: 3366 },
    naturalHeight: { value: 16715 },
  });
  fireEvent.load(img);
  return { img, surface: screen.getByRole("region", { name: "Schematic canvas" }) };
}

it("fits the full FIFO image, zooms at the pointer, pans, and restores the fit", () => {
  const { img, surface } = mount();
  const zoom = screen.getByLabelText("Zoom level");
  expect(zoom.textContent).toBe("3%");
  const fitted = img.style.transform;
  fireEvent.wheel(surface, { clientX: 450, clientY: 270, deltaY: -300 });
  expect(Number.parseFloat(zoom.textContent!)).toBeGreaterThan(3);
  const zoomed = img.style.transform;
  fireEvent.keyDown(surface, { key: "ArrowDown" });
  expect(img.style.transform).not.toBe(zoomed);
  fireEvent.click(screen.getByRole("button", { name: "Fit view" }));
  expect(img.style.transform).toBe(fitted);
});

it("returns from in-app full screen on Escape without resetting zoom", () => {
  mount();
  fireEvent.click(screen.getByRole("button", { name: "Zoom in" }));
  const zoom = screen.getByLabelText("Zoom level").textContent;
  fireEvent.click(screen.getByRole("button", { name: "Full screen" }));
  const dialog = screen.getByRole("dialog", { name: "Full screen schematic" });
  expect(within(dialog).getByRole("button", { name: "Exit full screen" })).toBeTruthy();
  expect(within(dialog).getByLabelText("Zoom level").textContent).toBe(zoom);
  fireEvent(dialog, new Event("cancel", { cancelable: true }));
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(screen.getByLabelText("Zoom level").textContent).toBe(zoom);
});
