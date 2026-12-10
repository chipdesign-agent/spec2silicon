/**
 * useCanvasShell 的两条页面测不出来的约定：
 * 1. 宽度值域由 clamp 兜住，坏输入回到默认而不是把 NaN 写进样式。
 * 2. 只读偏好时不写盘；用户真的动过之后才持久化。
 */
import { act, renderHook } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import { clampRailWidth, RAIL_DEFAULT_WIDTH, RAIL_MAX_WIDTH, RAIL_MIN_WIDTH, useCanvasShell } from "./useCanvasShell";

const KEY = "cda.canvas.shell";

beforeEach(() => { window.localStorage.clear(); });

it("clamps the rail width instead of trusting the caller", () => {
  expect(clampRailWidth(Number.NaN)).toBe(RAIL_DEFAULT_WIDTH);
  expect(clampRailWidth(Infinity)).toBe(RAIL_MAX_WIDTH);
  expect(clampRailWidth(12)).toBe(RAIL_MIN_WIDTH);
  expect(clampRailWidth(400.6)).toBe(401);
  expect(clampRailWidth(RAIL_DEFAULT_WIDTH)).toBe(RAIL_DEFAULT_WIDTH);
});

it("does not create a preference entry just by reading one", () => {
  renderHook(() => useCanvasShell());
  expect(window.localStorage.getItem(KEY)).toBeNull();
});

it("persists the layout only after the user changes it", () => {
  const { result } = renderHook(() => useCanvasShell());
  expect(result.current.explorerCollapsed).toBe(false);

  act(() => result.current.toggleExplorer());
  const stored = JSON.parse(String(window.localStorage.getItem(KEY))) as { explorerCollapsed: boolean };
  expect(stored.explorerCollapsed).toBe(true);

  act(() => result.current.setRailWidth(9999));
  const resized = JSON.parse(String(window.localStorage.getItem(KEY))) as { railWidth: number };
  expect(resized.railWidth).toBe(RAIL_MAX_WIDTH);
  expect(result.current.remembered).toBe(true);
});

it("reports honestly when storage rejects the write", () => {
  const spy = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
    throw new Error("quota exceeded");
  });
  try {
    const { result } = renderHook(() => useCanvasShell());
    act(() => result.current.toggleRail());
    expect(result.current.railCollapsed).toBe(true);
    expect(result.current.remembered).toBe(false);
  } finally {
    spy.mockRestore();
  }
});
