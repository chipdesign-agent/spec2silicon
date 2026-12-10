/**
 * 画布右下角的 Minimap：把当前 scope 的块按真实坐标缩成缩略图，
 * 并用方框标出当前可见区域。点击/拖动缩略图把该世界坐标移到画布中心。
 *
 * 只画块与可见区域，不画连线：缩略图上连线会糊成一团，没有定位价值。
 */
import { useCallback, useEffect, useRef } from "react";

import { BLOCK_WIDTH, blockHeight, listBlocks } from "../../lib/blockdiagram/doc";
import { readPalette } from "../../lib/blockdiagram/render/palette";
import { blocksBounds } from "../../lib/blockdiagram/viewport";
import type { BlockEditor } from "./useBlockEditor";

const WIDTH = 168;
const HEIGHT = 112;
const PAD = 6;

export function CanvasMinimap({ editor }: { editor: BlockEditor }): JSX.Element {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const draggingRef = useRef(false);

  const { doc, scopeId, viewport, viewportSize, selection } = editor;

  const geometry = useCallback((): {
    scale: number;
    offsetX: number;
    offsetY: number;
    bounds: { x: number; y: number; width: number; height: number };
  } => {
    const bounds = blocksBounds(doc, scopeId);
    const scale = Math.min(
      (WIDTH - PAD * 2) / Math.max(1, bounds.width),
      (HEIGHT - PAD * 2) / Math.max(1, bounds.height),
    );
    return {
      scale,
      offsetX: PAD + (WIDTH - PAD * 2 - bounds.width * scale) / 2 - bounds.x * scale,
      offsetY: PAD + (HEIGHT - PAD * 2 - bounds.height * scale) / 2 - bounds.y * scale,
      bounds,
    };
  }, [doc, scopeId]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (canvas === null) {
      return;
    }
    const dpr = typeof window === "undefined" ? 1 : window.devicePixelRatio || 1;
    canvas.width = Math.round(WIDTH * dpr);
    canvas.height = Math.round(HEIGHT * dpr);
    const ctx = canvas.getContext("2d");
    if (ctx === null) {
      return;
    }
    const palette = readPalette(canvas);
    const { scale, offsetX, offsetY } = geometry();
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, WIDTH, HEIGHT);
    ctx.fillStyle = palette.panel;
    ctx.fillRect(0, 0, WIDTH, HEIGHT);

    const selected = new Set(selection.blocks);
    for (const block of listBlocks(doc, scopeId)) {
      const x = block.x * scale + offsetX;
      const y = block.y * scale + offsetY;
      const w = Math.max(2, BLOCK_WIDTH * scale);
      const h = Math.max(1.5, blockHeight(block) * scale);
      const tone = palette.kind[block.kind];
      ctx.fillStyle = selected.has(block.id) ? palette.selection : tone.fill;
      ctx.fillRect(x, y, w, h);
      ctx.strokeStyle = selected.has(block.id) ? palette.selection : tone.stroke;
      ctx.lineWidth = 0.6;
      ctx.strokeRect(x + 0.3, y + 0.3, Math.max(1, w - 0.6), Math.max(1, h - 0.6));
    }

    // 可见区域：屏幕矩形反算回世界坐标。
    const k = viewport.k === 0 ? 1 : viewport.k;
    const viewX = -viewport.x / k;
    const viewY = -viewport.y / k;
    const viewW = viewportSize.width / k;
    const viewH = viewportSize.height / k;
    ctx.strokeStyle = palette.accent;
    ctx.lineWidth = 1;
    ctx.strokeRect(viewX * scale + offsetX, viewY * scale + offsetY, viewW * scale, viewH * scale);
  }, [doc, scopeId, viewport, viewportSize, selection, geometry]);

  const moveTo = useCallback(
    (clientX: number, clientY: number): void => {
      const canvas = canvasRef.current;
      if (canvas === null) {
        return;
      }
      const rect = canvas.getBoundingClientRect();
      const { scale, offsetX, offsetY } = geometry();
      const sx = clientX - rect.left;
      const sy = clientY - rect.top;
      editorRef.current.centerOnWorld({ x: (sx - offsetX) / scale, y: (sy - offsetY) / scale });
    },
    [geometry],
  );

  // 用 ref 拿最新 editor，避免 geometry 变化时重建指针回调。
  const editorRef = useRef(editor);
  editorRef.current = editor;

  return (
    <div className="ws-minimap" aria-label="Minimap">
      <canvas
        ref={canvasRef}
        style={{ width: `${WIDTH}px`, height: `${HEIGHT}px` }}
        onPointerDown={(event) => {
          draggingRef.current = true;
          event.currentTarget.setPointerCapture?.(event.pointerId);
          moveTo(event.clientX, event.clientY);
        }}
        onPointerMove={(event) => {
          if (draggingRef.current) {
            moveTo(event.clientX, event.clientY);
          }
        }}
        onPointerUp={(event) => {
          draggingRef.current = false;
          event.currentTarget.releasePointerCapture?.(event.pointerId);
        }}
        onPointerCancel={() => {
          draggingRef.current = false;
        }}
      />
    </div>
  );
}
