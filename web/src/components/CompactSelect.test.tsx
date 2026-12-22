import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { CompactSelect } from "./CompactSelect";
import { UserAvatar, userInitial } from "./UserAvatar";

it("keeps the initial inside a shared circular avatar for names and subject fallbacks", () => {
  expect(userInitial("xtp111")).toBe("X");
  expect(userInitial("user:xtp111")).toBe("X");
  expect(userInitial("  ")).toBe("?");
  expect(userInitial("Élodie")).toBe("É");
  const { container } = render(<UserAvatar name="xtp111" />);
  expect(container.querySelector(".user-avatar")?.textContent?.trim()).toBe("X");
});
it("preserves full labels in the menu and commits keyboard selection without changing values", () => {
  const label = "Long workspace ".repeat(20);
  const onChange = vi.fn();
  render(<CompactSelect label="Workspace" value="one" options={[
    { label, value: "one", detail: "Full project name" }, { label: "Second", value: "two" },
  ]} onChange={onChange} />);
  const combo = screen.getByRole("combobox");
  expect(combo.getAttribute("title")).toContain(label);
  fireEvent.keyDown(combo, { key: "ArrowDown" });
  expect(screen.getByRole("option", { selected: true }).textContent).toContain(label);
  fireEvent.keyDown(combo, { key: "ArrowDown" });
  fireEvent.keyDown(combo, { key: "Enter" });
  expect(onChange).toHaveBeenCalledWith("two");
  expect(screen.queryByRole("listbox")).toBeNull();
  expect(document.activeElement).toBe(combo);
});
it("closes on Escape and outside click and respects the pending-action disabled state", () => {
  const onChange = vi.fn();
  const props = { label: "Workspace", value: "a", options: [{ label: "Alpha", value: "a" }], onChange };
  const { rerender } = render(<CompactSelect {...props} />);
  const combo = screen.getByRole("combobox");
  fireEvent.click(combo);
  fireEvent.keyDown(combo, { key: "Escape" });
  expect(screen.queryByRole("listbox")).toBeNull();
  fireEvent.click(combo);
  fireEvent.pointerDown(document.body);
  expect(screen.queryByRole("listbox")).toBeNull();
  rerender(<CompactSelect {...props} disabled />);
  fireEvent.click(combo);
  expect(screen.queryByRole("listbox")).toBeNull();
  expect(onChange).not.toHaveBeenCalled();
});
