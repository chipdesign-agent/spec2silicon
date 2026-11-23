/**
 * 快捷键契约：编辑框里不抢键、Esc 由外层处理、修饰键组合稳定。
 */
import { describe, expect, it } from "vitest";

import { isEditableTarget, resolveHotkey } from "./hotkeys";

describe("resolveHotkey", () => {
  it("maps undo, redo and history shortcuts", () => {
    expect(resolveHotkey({ key: "z", ctrlKey: true })).toBe("undo");
    expect(resolveHotkey({ key: "Z", metaKey: true })).toBe("undo");
    expect(resolveHotkey({ key: "z", ctrlKey: true, shiftKey: true })).toBe("redo");
    expect(resolveHotkey({ key: "y", ctrlKey: true })).toBe("redo");
  });

  it("maps clipboard and view commands", () => {
    expect(resolveHotkey({ key: "a", ctrlKey: true })).toBe("select-all");
    expect(resolveHotkey({ key: "c", ctrlKey: true })).toBe("copy");
    expect(resolveHotkey({ key: "v", ctrlKey: true })).toBe("paste");
    expect(resolveHotkey({ key: "d", ctrlKey: true })).toBe("duplicate");
    expect(resolveHotkey({ key: "k", ctrlKey: true })).toBe("command-palette");
    expect(resolveHotkey({ key: "=", ctrlKey: true })).toBe("zoom-in");
    expect(resolveHotkey({ key: "-", ctrlKey: true })).toBe("zoom-out");
    expect(resolveHotkey({ key: "0", ctrlKey: true })).toBe("fit");
    expect(resolveHotkey({ key: "f" })).toBe("fit");
    expect(resolveHotkey({ key: "F", shiftKey: true })).toBeNull();
  });

  it("maps delete and escape outside inputs", () => {
    expect(resolveHotkey({ key: "Delete" })).toBe("delete");
    expect(resolveHotkey({ key: "Backspace" })).toBe("delete");
    expect(resolveHotkey({ key: "Escape" })).toBe("escape");
    expect(resolveHotkey({ key: "Alt" })).toBeNull();
    expect(resolveHotkey({ key: "q" })).toBeNull();
  });

  it("leaves text fields alone so typing never edits the diagram", () => {
    const input = { tagName: "INPUT", type: "text" };
    expect(resolveHotkey({ key: "Backspace", target: input })).toBeNull();
    expect(resolveHotkey({ key: "Delete", target: input })).toBeNull();
    expect(resolveHotkey({ key: "z", ctrlKey: true, target: input })).toBeNull();
    expect(resolveHotkey({ key: "Escape", target: input })).toBeNull();
    expect(resolveHotkey({ key: "Escape", target: { tagName: "TEXTAREA" } })).toBeNull();
    expect(resolveHotkey({ key: "Escape", target: { isContentEditable: true } })).toBeNull();
    expect(resolveHotkey({ key: "Escape", target: { tagName: "SELECT" } })).toBeNull();
  });

  it("still allows shortcuts on buttons and checkboxes", () => {
    expect(isEditableTarget({ tagName: "BUTTON" })).toBe(false);
    expect(isEditableTarget({ tagName: "INPUT", type: "checkbox" })).toBe(false);
    expect(isEditableTarget({ tagName: "INPUT", type: "range" })).toBe(false);
    expect(resolveHotkey({ key: "Escape", target: { tagName: "BUTTON" } })).toBe("escape");
  });

  it("ignores Alt combinations so the browser menu keeps working", () => {
    expect(resolveHotkey({ key: "z", altKey: true })).toBeNull();
    expect(resolveHotkey({ key: "Delete", altKey: true })).toBeNull();
  });
});
