/**
 * 编辑器状态层契约：草稿读取超时降级、适配后平移不跳变。
 *
 * 这两个都是"页面卡住 / 拖不动"类缺陷的回归测试：
 * - 草稿存储不回应时，saveState 必须离开 loading 并给出提示；
 * - 平移必须从当前（适配后的）视口起算，而不是被 fit 前的旧视口覆盖。
 */
import { act, renderHook, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { DraftLoadResult, DraftStore } from "../../lib/blockdiagram/drafts";
import { docFromLegacy } from "../../lib/blockdiagram/doc";
import type { CanvasDoc } from "../../lib/blockdiagram/types";
import { FIT_MIN_ZOOM } from "../../lib/blockdiagram/viewport";
import { fifoStarterDesign } from "../../lib/rtlDesign";
import { useBlockEditor } from "./useBlockEditor";

function stubStore(load: (design: string) => Promise<DraftLoadResult>): DraftStore {
  return {
    kind: "memory",
    load,
    list: async () => [],
    save: async () => undefined,
    clear: async () => undefined,
  };
}

const EMPTY: DraftLoadResult = { doc: null, source: "none", migrated: false, error: null };

describe("useBlockEditor", () => {
  it("frames a wide hosted diagram on the first real measurement and on explicit Fit", () => {
    const doc = docFromLegacy(fifoStarterDesign());
    const far = Object.values(doc.blocks).at(-1)!;
    far.x = 4200;
    const { result } = renderHook(() => useBlockEditor("fifo", { hosted: { initialDoc: doc, onChange: () => undefined } }));
    act(() => result.current.setViewportSize(640, 480));
    const initial = result.current.viewport;
    expect(initial.x + (far.x + 190) * initial.k).toBeLessThanOrEqual(640);
    act(() => result.current.zoomBy(3));
    act(() => result.current.fitToContent());
    expect(result.current.viewport).toEqual(initial);
  });

  it("leaves the loading state when the draft store never answers", async () => {
    const store = stubStore(() => new Promise<DraftLoadResult>(() => undefined));
    const { result } = renderHook(() => useBlockEditor("fifo", { store, loadTimeoutMs: 20 }));

    await waitFor(() => expect(result.current.saveState).not.toBe("loading"), { timeout: 2000 });
    expect(result.current.saveState).toBe("saved");
    expect(result.current.saveError).toBeNull();
    expect(result.current.notice).toMatch(/did not answer within/);
    expect(result.current.blocks.length).toBeGreaterThan(0);
    expect(result.current.viewport.k).toBeGreaterThanOrEqual(FIT_MIN_ZOOM);
  });

  it("adopts a late draft when the user has not edited the template yet", async () => {
    const base = docFromLegacy(fifoStarterDesign());
    const first = Object.keys(base.blocks)[0] as string;
    const original = base.blocks[first];
    if (original === undefined) {
      throw new Error("template has no blocks");
    }
    const late: CanvasDoc = {
      ...base,
      blocks: { ...base.blocks, [first]: { ...original, name: "late_draft_marker" } },
    };
    const store = stubStore(
      () =>
        new Promise<DraftLoadResult>((resolve) => {
          setTimeout(() => resolve({ doc: late, source: "indexeddb", migrated: false, error: null }), 60);
        }),
    );
    const { result } = renderHook(() => useBlockEditor("fifo", { store, loadTimeoutMs: 10 }));

    await waitFor(
      () => expect(result.current.blocks.some((block) => block.name === "late_draft_marker")).toBe(true),
      { timeout: 2000 },
    );
  });

  it("pans from the fitted viewport without resetting the zoom", async () => {
    const store = stubStore(async () => EMPTY);
    const { result } = renderHook(() => useBlockEditor("fifo", { store }));

    await waitFor(() => expect(result.current.saveState).not.toBe("loading"), { timeout: 2000 });
    act(() => result.current.setViewportSize(1200, 820));
    const before = result.current.viewport;
    expect(before.k).toBeGreaterThanOrEqual(FIT_MIN_ZOOM);

    act(() => result.current.panByScreen(-40, 25));
    expect(result.current.viewport.k).toBe(before.k);
    expect(result.current.viewport.x).toBeCloseTo(before.x - 40, 6);
    expect(result.current.viewport.y).toBeCloseTo(before.y + 25, 6);
  });
});
