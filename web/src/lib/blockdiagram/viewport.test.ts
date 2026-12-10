/**
 * 视口契约：坐标往返一致、缩放锚点不动、适应屏幕居中、LOD 阈值与吸附。
 */
import { describe, expect, it } from "vitest";

import { fifoStarterDesign } from "../rtlDesign";
import { docFromLegacy, docBounds } from "./doc";
import {
  FIT_MIN_ZOOM,
  LOD,
  MAX_ZOOM,
  MIN_ZOOM,
  fitTo,
  fitToReadable,
  lodFor,
  panBy,
  screenToWorld,
  snapPoint,
  snapValue,
  visibleWorldRect,
  viewportCenter,
  wheelZoomFactor,
  worldToScreen,
  zoomAt,
  zoomPercent,
  zoomTo,
} from "./viewport";
import type { Point, Viewport } from "./types";

const VIEWPORTS: Viewport[] = [
  { x: 0, y: 0, k: 1 },
  { x: -320, y: 140, k: 0.37 },
  { x: 1200, y: -80, k: 2.4 },
  { x: 0.5, y: -0.5, k: 0.05 },
];

const POINTS: Point[] = [
  { x: 0, y: 0 },
  { x: 190, y: 42 },
  { x: -503.25, y: 812.75 },
  { x: 1_000_000, y: -1_000_000 },
];

describe("coordinate transform", () => {
  it("round-trips world and screen coordinates without drift", () => {
    for (const viewport of VIEWPORTS) {
      for (const point of POINTS) {
        const screen = worldToScreen(viewport, point);
        const back = screenToWorld(viewport, screen);
        expect(back.x).toBeCloseTo(point.x, 6);
        expect(back.y).toBeCloseTo(point.y, 6);
      }
    }
  });

  it("keeps the world point under the cursor fixed while zooming", () => {
    const anchor = { x: 640, y: 360 };
    for (const viewport of VIEWPORTS) {
      const before = screenToWorld(viewport, anchor);
      const zoomed = zoomAt(viewport, anchor, 1.35);
      const after = screenToWorld(zoomed, anchor);
      expect(after.x).toBeCloseTo(before.x, 6);
      expect(after.y).toBeCloseTo(before.y, 6);
      expect(zoomed.k).toBeGreaterThanOrEqual(viewport.k);
    }
  });

  it("maps wheel deltas to continuous zoom anchored at the pointer", () => {
    expect(wheelZoomFactor(0)).toBe(1);
    // 向下滚缩小、向上滚放大，且同一增量正反方向互为倒数（不是固定档位）。
    expect(wheelZoomFactor(100)).toBeLessThan(1);
    expect(wheelZoomFactor(-100)).toBeGreaterThan(1);
    expect(wheelZoomFactor(-100)).toBeCloseTo(1 / wheelZoomFactor(100), 12);
    // 行/页模式先换算成像素，否则 Firefox 下一格只有 3px 的“死区”。
    expect(wheelZoomFactor(3, 1)).toBeCloseTo(wheelZoomFactor(48), 12);
    expect(wheelZoomFactor(1, 2, 900)).toBeCloseTo(wheelZoomFactor(900), 12);
    // 多个小增量连乘 ≈ 一次大增量，说明缩放是连续的。
    const stepped = wheelZoomFactor(20) * wheelZoomFactor(20) * wheelZoomFactor(60);
    expect(stepped).toBeCloseTo(wheelZoomFactor(100), 10);

    // 与 zoomAt 组合后，光标下的世界坐标必须原地不动。
    const viewport: Viewport = { x: -40, y: 12, k: 0.83 };
    const anchor: Point = { x: 317, y: 211 };
    const before = screenToWorld(viewport, anchor);
    const zoomed = zoomAt(viewport, anchor, wheelZoomFactor(-120));
    const after = screenToWorld(zoomed, anchor);
    expect(after.x).toBeCloseTo(before.x, 9);
    expect(after.y).toBeCloseTo(before.y, 9);
    expect(zoomed.k).toBeGreaterThan(viewport.k);
  });

  it("clamps zoom and pan translates the origin", () => {
    const base: Viewport = { x: 0, y: 0, k: 1 };
    expect(zoomAt(base, { x: 0, y: 0 }, 1000).k).toBe(MAX_ZOOM);
    expect(zoomAt(base, { x: 0, y: 0 }, 0.0001).k).toBe(MIN_ZOOM);
    const clamped = zoomTo({ x: 0, y: 0, k: 1 }, { x: 0, y: 0 }, 99);
    expect(clamped.k).toBe(MAX_ZOOM);
    expect(panBy(base, 12, -8)).toEqual({ x: 12, y: -8, k: 1 });
    expect(zoomPercent({ x: 0, y: 0, k: 0.456 })).toBe(46);
  });

  it("reports the visible world rectangle and its center", () => {
    const viewport: Viewport = { x: 100, y: 50, k: 2 };
    const rect = visibleWorldRect(viewport, { width: 800, height: 600 });
    expect(rect).toEqual({ x: -50, y: -25, width: 400, height: 300 });
    const center = viewportCenter(viewport, { width: 800, height: 600 });
    expect(center.x).toBeCloseTo(150, 6);
    expect(center.y).toBeCloseTo(125, 6);
  });
});

describe("fitTo", () => {
  it("centers content and respects the padding", () => {
    const content = { x: 100, y: 100, width: 400, height: 300 };
    const size = { width: 1000, height: 700 };
    const viewport = fitTo(content, size, 50);
    const topLeft = worldToScreen(viewport, { x: content.x, y: content.y });
    const bottomRight = worldToScreen(viewport, {
      x: content.x + content.width,
      y: content.y + content.height,
    });
    expect(topLeft.x).toBeCloseTo(100, 6);
    expect(bottomRight.x).toBeCloseTo(900, 6);
    expect((topLeft.y + bottomRight.y) / 2).toBeCloseTo(size.height / 2, 6);
  });

  it("fits the FIFO template and survives a zero-size canvas", () => {
    const doc = docFromLegacy(fifoStarterDesign());
    const bounds = docBounds(doc, null);
    const viewport = fitTo(bounds, { width: 1440, height: 900 });
    expect(viewport.k).toBeGreaterThan(0.2);
    expect(viewport.k).toBeLessThanOrEqual(MAX_ZOOM);
    const fallback = fitTo(bounds, { width: 0, height: 0 });
    expect(fallback.k).toBe(1);
  });
});

describe("fitToReadable", () => {
  it("keeps the FIFO template readable instead of shrinking below the label threshold", () => {
    const doc = docFromLegacy(fifoStarterDesign());
    const bounds = docBounds(doc, null);
    for (const size of [{ width: 1440, height: 900 }, { width: 1280, height: 720 }]) {
      const viewport = fitToReadable(bounds, size);
      expect(viewport.k).toBeGreaterThanOrEqual(FIT_MIN_ZOOM);
      expect(viewport.k).toBeGreaterThanOrEqual(LOD.labels);
    }
  });

  it("centers oversized content at the floor and leaves the rest to panning", () => {
    const content = { x: -2000, y: -1000, width: 4000, height: 2000 };
    const size = { width: 800, height: 600 };
    const viewport = fitTo(content, size, 40, FIT_MIN_ZOOM);
    expect(viewport.k).toBe(FIT_MIN_ZOOM);
    const center = worldToScreen(viewport, {
      x: content.x + content.width / 2,
      y: content.y + content.height / 2,
    });
    expect(center.x).toBeCloseTo(size.width / 2, 6);
    expect(center.y).toBeCloseTo(size.height / 2, 6);
  });

  it("keeps the plain fitTo behavior when no floor is requested", () => {
    const content = { x: 0, y: 0, width: 4000, height: 2000 };
    expect(fitTo(content, { width: 800, height: 600 }, 40).k).toBeLessThan(FIT_MIN_ZOOM);
  });
});

describe("snap and LOD", () => {
  it("snaps values and points to the grid", () => {
    expect(snapValue(13, 20)).toBe(20);
    expect(snapValue(29, 20)).toBe(20);
    expect(snapValue(31, 20)).toBe(40);
    expect(snapValue(13.4, 0)).toBe(13);
    expect(snapPoint({ x: 44, y: 71 }, 20)).toEqual({ x: 40, y: 80 });
  });

  it("degrades blocks in the documented order", () => {
    expect(lodFor(LOD.labels + 0.1)).toBe("full");
    expect(lodFor(LOD.text + 0.01)).toBe("block");
    expect(lodFor(LOD.text - 0.01)).toBe("solid");
    expect(LOD.ports).toBeLessThan(LOD.text);
    expect(LOD.nets).toBeLessThan(LOD.ports);
  });
});
