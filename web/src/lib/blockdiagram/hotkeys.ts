/**
 * 键盘快捷键解析：纯函数，便于单测。
 *
 * 输入框/可编辑元素聚焦时不抢键（Esc 由输入框自己处理），这样在检查器里
 * 改名字按 Backspace 不会删块，按 Esc 也不会退出编辑器。
 */

export type HotkeyCommand =
  | "undo"
  | "redo"
  | "delete"
  | "copy"
  | "paste"
  | "duplicate"
  | "select-all"
  | "escape"
  | "fit"
  | "command-palette"
  | "zoom-in"
  | "zoom-out";

export interface KeyTargetLike {
  tagName?: string;
  isContentEditable?: boolean;
  type?: string;
  getAttribute?: (name: string) => string | null;
}

export interface KeyInput {
  key: string;
  code?: string;
  ctrlKey?: boolean;
  metaKey?: boolean;
  shiftKey?: boolean;
  altKey?: boolean;
  repeat?: boolean;
  target?: KeyTargetLike | null;
}

const NON_TEXT_INPUTS = new Set([
  "button",
  "checkbox",
  "radio",
  "range",
  "color",
  "file",
  "submit",
  "reset",
  "image",
]);

export function isEditableTarget(target: KeyTargetLike | null | undefined): boolean {
  if (target === null || target === undefined) {
    return false;
  }
  if (target.isContentEditable === true) {
    return true;
  }
  const tag = (target.tagName ?? "").toLowerCase();
  if (tag === "textarea" || tag === "select") {
    return true;
  }
  if (tag === "input") {
    const type = (target.type ?? "text").toLowerCase();
    return !NON_TEXT_INPUTS.has(type);
  }
  return false;
}

export function resolveHotkey(input: KeyInput): HotkeyCommand | null {
  if (isEditableTarget(input.target)) {
    return null;
  }
  if (input.altKey === true) {
    return null;
  }
  const mod = input.ctrlKey === true || input.metaKey === true;
  const key = input.key.toLowerCase();

  if (mod) {
    switch (key) {
      case "z":
        return input.shiftKey === true ? "redo" : "undo";
      case "y":
        return "redo";
      case "a":
        return "select-all";
      case "c":
        return "copy";
      case "v":
        return "paste";
      case "d":
        return "duplicate";
      case "k":
        return "command-palette";
      case "=":
      case "+":
        return "zoom-in";
      case "-":
        return "zoom-out";
      case "0":
        return "fit";
      default:
        return null;
    }
  }

  switch (input.key) {
    case "Delete":
    case "Backspace":
      return "delete";
    case "Escape":
      return "escape";
    default:
      break;
  }
  if (key === "f" && input.shiftKey !== true) {
    return "fit";
  }
  return null;
}
