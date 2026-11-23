/**
 * Canvas 2D 编辑面：只做"指针 → 命令"的翻译，文档语义全部在 useBlockEditor 里。
 *
 * 交互约定：
 * - 左键点端口 = 起线/落线（点击式，不画临时线，Esc 取消）；
 * - 左键拖块 = 移动（拖拽中指实时移动，抬手提交一条 move 补丁进撤销栈）；
 * - 左键拖空白 = 框选；空格/中键/右键拖 = 平移；滚轮 = 平移；Ctrl/⌘ + 滚轮 = 以指针为锚点缩放；
 * - 双击有子图的块进入子图，双击空白适配全图；
 * - Ctrl/⌘ + K 打开命令面板（面板本体在页面层，画布只负责转交）；
 * - Esc 分级：先取消起线，再清空选择，都没有时退出沉浸画布（回到控制台）。
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { PointerEvent as ReactPointerEvent } from "react";

import { childrenOf } from "../../lib/blockdiagram/doc";
import { resolveHotkey } from "../../lib/blockdiagram/hotkeys";
import { Canvas2DRenderer } from "../../lib/blockdiagram/render/canvas2d";
import { netTitle } from "../../lib/blockdiagram/render/geometry";
import { paletteSignature, readPalette } from "../../lib/blockdiagram/render/palette";
import type { Palette } from "../../lib/blockdiagram/render/types";
import { clearSelection } from "../../lib/blockdiagram/selection";
import type { Point, Rect } from "../../lib/blockdiagram/types";
import { screenToWorld } from "../../lib/blockdiagram/viewport";
import type { BlockEditor } from "./useBlockEditor";

interface BlockCanvasProps {
  editor: BlockEditor;
  /** 工具条/右键菜单的 "Ask AI"：把焦点送到右侧评审面板。 */
  onAskAi?: () => void;
  /** Ctrl/Cmd+K：打开命令面板（面板本体由页面渲染）。 */
  onCommandPalette?: () => void;
  /** 无待办交互且无选中时按 Esc：退出沉浸画布，回到控制台。 */
  onExit?: () => void;
}

type DragState =
  | { mode: "pan"; start: Point; last: Point; button: number }
  | { mode: "move"; start: Point; origins: Array<{ block_id: string; x: number; y: number }> }
  | { mode: "marquee"; start: Point; current: Point; additive: boolean };

const PORT_SLACK = 6;
const CLICK_SLOP = 4;

function normalizeRect(rect: Rect): Rect {
  return {
    x: rect.width < 0 ? rect.x + rect.width : rect.x,
    y: rect.height < 0 ? rect.y + rect.height : rect.y,
    width: Math.abs(rect.width),
    height: Math.abs(rect.height),
  };
}

function sameHover(
  a: { block: string | null; net: string | null; port: { block: string; port: string } | null },
  b: { block: string | null; net: string | null; port: { block: string; port: string } | null },
): boolean {
  return (
    a.block === b.block &&
    a.net === b.net &&
    (a.port?.block ?? null) === (b.port?.block ?? null) &&
    (a.port?.port ?? null) === (b.port?.port ?? null)
  );
}

export function BlockCanvas({ editor, onAskAi, onExit, onCommandPalette }: BlockCanvasProps): JSX.Element {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const rendererRef = useRef<Canvas2DRenderer | null>(null);
  const editorRef = useRef(editor);
  editorRef.current = editor;
  const askAiRef = useRef(onAskAi);
  askAiRef.current = onAskAi;
  const paletteRef = useRef(onCommandPalette);
  paletteRef.current = onCommandPalette;
  const exitRef = useRef(onExit);
  exitRef.current = onExit;

  const dragRef = useRef<DragState | null>(null);
  const spaceRef = useRef(false);
  const hoverFrameRef = useRef<number | null>(null);
  const lastPointRef = useRef<Point | null>(null);

  const [palette, setPalette] = useState<Palette>(() => readPalette(null));
  const [marquee, setMarquee] = useState<Rect | null>(null);
  const [spaceHeld, setSpaceHeld] = useState(false);
  const [panning, setPanning] = useState(false);
  const [pointer, setPointer] = useState<Point>({ x: 0, y: 0 });
  const [menu, setMenu] = useState<{ x: number; y: number; blockId: string | null; name: string | null } | null>(null);
  // 键盘监听是 [] 依赖的全局 effect，用 ref 读取当前菜单状态。
  const menuOpenRef = useRef(false);
  menuOpenRef.current = menu !== null;

  const { doc, scopeId, index, viewport, selection, hover, issues, style, showGrid, showNetNames } = editor;

  const localPoint = useCallback((clientX: number, clientY: number): Point => {
    const canvas = canvasRef.current;
    const rect = canvas?.getBoundingClientRect();
    return { x: clientX - (rect?.left ?? 0), y: clientY - (rect?.top ?? 0) };
  }, []);

  const cursor = useMemo(() => {
    if (panning) {
      return "grabbing";
    }
    if (spaceHeld) {
      return "grab";
    }
    if (hover.port !== null) {
      return "crosshair";
    }
    if (hover.block !== null) {
      return "move";
    }
    if (hover.net !== null) {
      return "pointer";
    }
    return "default";
  }, [hover.block, hover.net, hover.port, panning, spaceHeld]);

  // 悬停块时在指针旁显示完整名称：画布内的名字可能因宽度不足被截成省略号。
  const hoveredBlockName = hover.block === null ? null : doc.blocks[hover.block]?.name ?? null;
  // 悬停连线时显示网名与位宽；块优先（块名在画布上被截断更需要 tooltip）。
  const hoveredNet = hover.net === null ? null : doc.nets[hover.net] ?? null;
  const tooltipText = hoveredBlockName ?? (hoveredNet === null ? null : netTitle(doc, hoveredNet));

  // 渲染器生命周期。
  useEffect(() => {
    const canvas = canvasRef.current;
    if (canvas === null) {
      return;
    }
    const renderer = new Canvas2DRenderer(canvas);
    rendererRef.current = renderer;
    return () => {
      renderer.dispose();
      rendererRef.current = null;
    };
  }, []);

  // 尺寸跟随容器；首帧尺寸交给 editor 做一次自适应。
  useEffect(() => {
    const wrap = wrapRef.current;
    const canvas = canvasRef.current;
    if (wrap === null || canvas === null) {
      return;
    }
    const apply = (width: number, height: number): void => {
      const dpr = typeof window === "undefined" ? 1 : window.devicePixelRatio || 1;
      rendererRef.current?.setSize(width, height, dpr);
      editorRef.current.setViewportSize(width, height);
      rendererRef.current?.invalidate();
    };
    const rect = wrap.getBoundingClientRect();
    apply(Math.max(1, rect.width), Math.max(1, rect.height));
    if (typeof ResizeObserver === "undefined") {
      return;
    }
    const observer = new ResizeObserver((entries) => {
      const entry = entries[0];
      if (entry === undefined) {
        return;
      }
      const box = entry.contentRect;
      apply(Math.max(1, box.width), Math.max(1, box.height));
    });
    observer.observe(wrap);
    return () => observer.disconnect();
  }, []);

  // 主题令牌可能随深浅色切换，读一次回调指纹比对。
  useEffect(() => {
    const read = (): void => {
      const next = readPalette(canvasRef.current);
      setPalette((prev) => (paletteSignature(prev) === paletteSignature(next) ? prev : next));
    };
    read();
    if (typeof MutationObserver === "undefined" || typeof document === "undefined") {
      return;
    }
    const observer = new MutationObserver(read);
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ["class", "style", "data-theme"] });
    return () => observer.disconnect();
  }, []);

  // 场景 → 渲染器；doc/selection 等任一变化都重绘一帧。
  useEffect(() => {
    const renderer = rendererRef.current;
    if (renderer === null) {
      return;
    }
    renderer.setScene({
      doc,
      scopeId,
      index,
      viewport,
      selection,
      hover,
      issues,
      style,
      palette,
      showGrid,
      showNetNames,
    });
    renderer.flush();
  }, [doc, scopeId, index, viewport, selection, hover, issues, style, palette, showGrid, showNetNames]);

  const pickHover = useCallback((point: Point) => {
    const renderer = rendererRef.current;
    if (renderer === null) {
      return;
    }
    const editorNow = editorRef.current;
    const current = editorNow.hover;
    const port = renderer.hitTestPort(point, PORT_SLACK);
    if (port !== null) {
      const next = { block: port.block, net: null, port };
      if (!sameHover(current, next)) {
        editorNow.setHover(next);
      }
      return;
    }
    const block = renderer.hitTestBlock(point, 0);
    if (block !== null) {
      const next = { block, net: null, port: null };
      if (!sameHover(current, next)) {
        editorNow.setHover(next);
      }
      return;
    }
    const net = renderer.hitTestNet(point, 3);
    if (!sameHover(current, { block: null, net, port: null })) {
      editorNow.setHover({ block: null, net, port: null });
    }
  }, []);

  const scheduleHover = useCallback(
    (point: Point): void => {
      lastPointRef.current = point;
      const run = (): void => {
        hoverFrameRef.current = null;
        const last = lastPointRef.current;
        if (last !== null) {
          setPointer(last);
          pickHover(last);
        }
      };
      if (hoverFrameRef.current !== null) {
        return;
      }
      if (typeof requestAnimationFrame === "function") {
        hoverFrameRef.current = requestAnimationFrame(run);
      } else {
        run();
      }
    },
    [pickHover],
  );

  const onPointerDown = useCallback(
    (event: ReactPointerEvent<HTMLCanvasElement>): void => {
      const canvas = canvasRef.current;
      if (canvas === null) {
        return;
      }
      const editorNow = editorRef.current;
      const point = localPoint(event.clientX, event.clientY);
      event.currentTarget.setPointerCapture?.(event.pointerId);
      event.preventDefault();
      setMenu(null);

      const panIntent = event.button === 1 || event.button === 2 || (event.button === 0 && spaceRef.current);
      if (panIntent) {
        dragRef.current = { mode: "pan", start: point, last: point, button: event.button };
        setPanning(true);
        return;
      }
      if (event.button !== 0) {
        return;
      }

      const renderer = rendererRef.current;
      if (renderer === null) {
        return;
      }
      const port = renderer.hitTestPort(point, PORT_SLACK);
      if (port !== null) {
        editorNow.clickPort(port);
        return;
      }
      const blockId = renderer.hitTestBlock(point, 0);
      if (blockId !== null) {
        const current = editorNow.selection;
        let ids = current.blocks;
        if (event.shiftKey) {
          ids = ids.includes(blockId) ? ids.filter((id) => id !== blockId) : [...ids, blockId];
        } else if (!ids.includes(blockId)) {
          ids = [blockId];
        }
        editorNow.setSelection({ blocks: ids, net: null });
        if (ids.length > 0 && ids.includes(blockId)) {
          const origins = ids.flatMap((id) => {
            const block = editorNow.doc.blocks[id];
            return block === undefined ? [] : [{ block_id: id, x: block.x, y: block.y }];
          });
          dragRef.current = { mode: "move", start: point, origins };
        }
        return;
      }
      const netId = renderer.hitTestNet(point, 3);
      if (netId !== null) {
        editorNow.setSelection({ blocks: [], net: netId });
        return;
      }
      dragRef.current = { mode: "marquee", start: point, current: point, additive: event.shiftKey };
      setMarquee({ x: point.x, y: point.y, width: 0, height: 0 });
      if (!event.shiftKey) {
        editorNow.setSelection(clearSelection());
      }
    },
    [localPoint],
  );

  const onPointerMove = useCallback(
    (event: ReactPointerEvent<HTMLCanvasElement>): void => {
      const point = localPoint(event.clientX, event.clientY);
      const drag = dragRef.current;
      if (drag === null) {
        scheduleHover(point);
        return;
      }
      if (drag.mode === "pan") {
        // 按上一次的位置算增量：用“起点→当前”会把已平移的位移重复叠加，出现加速漂移。
        const dx = point.x - drag.last.x;
        const dy = point.y - drag.last.y;
        drag.last = point;
        editorRef.current.panByScreen(dx, dy);
        return;
      }
      if (drag.mode === "move") {
        const k = editorRef.current.viewport.k === 0 ? 1 : editorRef.current.viewport.k;
        const dx = (point.x - drag.start.x) / k;
        const dy = (point.y - drag.start.y) / k;
        editorRef.current.moveLive(
          drag.origins.map((origin) => ({ block_id: origin.block_id, x: origin.x + dx, y: origin.y + dy })),
        );
        return;
      }
      drag.current = point;
      setMarquee(normalizeRect({ x: drag.start.x, y: drag.start.y, width: point.x - drag.start.x, height: point.y - drag.start.y }));
    },
    [localPoint, scheduleHover],
  );

  const finishDrag = useCallback(
    (event: ReactPointerEvent<HTMLCanvasElement>): void => {
      const drag = dragRef.current;
      dragRef.current = null;
      setPanning(false);
      event.currentTarget.releasePointerCapture?.(event.pointerId);
      if (drag === null) {
        return;
      }
      if (drag.mode === "pan") {
        // 右键短按（不拖动）= 上下文菜单；右键拖动仍是平移。
        const moved = Math.abs(drag.last.x - drag.start.x) + Math.abs(drag.last.y - drag.start.y);
        if (drag.button === 2 && moved < CLICK_SLOP) {
          const blockId = rendererRef.current?.hitTestBlock(drag.last, 0) ?? null;
          const name = blockId === null ? null : editorRef.current.doc.blocks[blockId]?.name ?? null;
          if (blockId !== null) {
            editorRef.current.setSelection({ blocks: [blockId], net: null });
          }
          setMenu({ x: drag.last.x, y: drag.last.y, blockId, name });
        }
        return;
      }
      if (drag.mode === "move") {
        editorRef.current.commitMove(drag.origins);
        return;
      }
      if (drag.mode !== "marquee") {
        return;
      }
      setMarquee(null);
      const rect = normalizeRect({
        x: drag.start.x,
        y: drag.start.y,
        width: drag.current.x - drag.start.x,
        height: drag.current.y - drag.start.y,
      });
      if (rect.width < CLICK_SLOP && rect.height < CLICK_SLOP) {
        return;
      }
      const topLeft = screenToWorld(editorRef.current.viewport, { x: rect.x, y: rect.y });
      const bottomRight = screenToWorld(editorRef.current.viewport, {
        x: rect.x + rect.width,
        y: rect.y + rect.height,
      });
      editorRef.current.selectInRect(
        { x: topLeft.x, y: topLeft.y, width: bottomRight.x - topLeft.x, height: bottomRight.y - topLeft.y },
        drag.additive,
      );
    },
    [],
  );

  const onPointerCancel = useCallback((): void => {
    dragRef.current = null;
    setMarquee(null);
    setPanning(false);
  }, []);

  const onDoubleClick = useCallback(
    (event: ReactPointerEvent<HTMLCanvasElement>): void => {
      const renderer = rendererRef.current;
      const editorNow = editorRef.current;
      if (renderer === null) {
        return;
      }
      const point = localPoint(event.clientX, event.clientY);
      const blockId = renderer.hitTestBlock(point, 0);
      if (blockId === null) {
        editorNow.fitToContent();
        return;
      }
      if (childrenOf(editorNow.doc, blockId).length > 0) {
        editorNow.setScope(blockId);
      }
    },
    [localPoint],
  );

  // 滚轮平移、Ctrl/⌘ + 滚轮缩放；非 passive，否则 preventDefault 无效（页面跟着滚）。
  useEffect(() => {
    const canvas = canvasRef.current;
    if (canvas === null) {
      return;
    }
    const onWheel = (event: WheelEvent): void => {
      event.preventDefault();
      if (event.ctrlKey || event.metaKey) {
        const factor = Math.exp(-event.deltaY * 0.0015);
        editorRef.current.zoomBy(factor, localPoint(event.clientX, event.clientY));
        return;
      }
      editorRef.current.panByScreen(-event.deltaX, -event.deltaY);
    };
    canvas.addEventListener("wheel", onWheel, { passive: false });
    return () => canvas.removeEventListener("wheel", onWheel);
  }, [localPoint]);

  // 快捷键与空格平移；输入框聚焦时 resolveHotkey 会返回 null。
  useEffect(() => {
    const isEditable = (target: EventTarget | null): boolean => {
      const element = target as HTMLElement | null;
      const tag = element?.tagName.toLowerCase() ?? "";
      if (tag === "textarea" || tag === "select") {
        return true;
      }
      if (tag === "input") {
        const type = ((element as HTMLInputElement).type || "text").toLowerCase();
        return type !== "checkbox" && type !== "radio" && type !== "button" && type !== "range" && type !== "color";
      }
      return element?.isContentEditable === true;
    };
    const onKeyDown = (event: KeyboardEvent): void => {
      if (event.key === " " && !isEditable(event.target)) {
        if (!spaceRef.current) {
          spaceRef.current = true;
          setSpaceHeld(true);
        }
        event.preventDefault();
        return;
      }
      const command = resolveHotkey({
        key: event.key,
        code: event.code,
        ctrlKey: event.ctrlKey,
        metaKey: event.metaKey,
        shiftKey: event.shiftKey,
        altKey: event.altKey,
        repeat: event.repeat,
        target: event.target as HTMLElement | null,
      });
      if (command === null) {
        return;
      }
      const editorNow = editorRef.current;
      switch (command) {
        case "undo":
          event.preventDefault();
          editorNow.undo();
          break;
        case "redo":
          event.preventDefault();
          editorNow.redo();
          break;
        case "delete":
          event.preventDefault();
          editorNow.deleteSelection();
          break;
        case "copy":
          event.preventDefault();
          editorNow.copySelection();
          break;
        case "paste":
          event.preventDefault();
          editorNow.paste();
          break;
        case "duplicate":
          event.preventDefault();
          editorNow.duplicateSelection();
          break;
        case "select-all":
          event.preventDefault();
          editorNow.selectAll();
          break;
        case "fit":
          event.preventDefault();
          editorNow.fitToContent();
          break;
        case "zoom-in":
          event.preventDefault();
          editorNow.zoomBy(1.2);
          break;
        case "zoom-out":
          event.preventDefault();
          editorNow.zoomBy(1 / 1.2);
          break;
        case "escape": {
          // 分级退出：起线中 → 取消起线；有选中/菜单 → 清掉；都没有 → 回控制台。
          if (menuOpenRef.current) {
            setMenu(null);
            break;
          }
          if (editorNow.pending !== null) {
            editorNow.cancelPending();
            break;
          }
          const selectionNow = editorNow.selection;
          if (selectionNow.blocks.length > 0 || selectionNow.net !== null) {
            editorNow.setSelection(clearSelection());
            break;
          }
          exitRef.current?.();
          break;
        }
        case "command-palette":
          event.preventDefault();
          paletteRef.current?.();
          break;
      }
    };
    const onKeyUp = (event: KeyboardEvent): void => {
      if (event.key === " ") {
        spaceRef.current = false;
        setSpaceHeld(false);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    window.addEventListener("keyup", onKeyUp);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      window.removeEventListener("keyup", onKeyUp);
      if (hoverFrameRef.current !== null && typeof cancelAnimationFrame === "function") {
        cancelAnimationFrame(hoverFrameRef.current);
        hoverFrameRef.current = null;
      }
    };
  }, []);

  const marqueeStyle =
    marquee === null
      ? undefined
      : { left: `${marquee.x}px`, top: `${marquee.y}px`, width: `${marquee.width}px`, height: `${marquee.height}px` };

  return (
    <div className="blocks-canvas-wrap" ref={wrapRef} data-testid="blocks-canvas-wrap">
      <canvas
        ref={canvasRef}
        className="blocks-canvas"
        data-testid="blocks-canvas"
        style={{ cursor }}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={finishDrag}
        onPointerCancel={onPointerCancel}
        onPointerLeave={onPointerCancel}
        onDoubleClick={onDoubleClick}
        onContextMenu={(event) => event.preventDefault()}
      />
      {marquee === null ? null : <div className="blocks-marquee" style={marqueeStyle} aria-hidden="true" />}
      {tooltipText === null ? null : (
        <div
          className="blocks-tooltip"
          role="tooltip"
          style={{ left: `${pointer.x + 14}px`, top: `${pointer.y + 16}px` }}
        >
          {tooltipText}
        </div>
      )}
      <div className="blocks-nav-hint">
        Pan: right/middle-drag or Space+drag · Zoom: Ctrl+wheel · Fit: F
      </div>
      {menu === null ? null : (
        <div
          className="blocks-context-menu"
          role="menu"
          style={{ left: `${menu.x}px`, top: `${menu.y}px` }}
        >
          <button
            type="button"
            role="menuitem"
            className="link-button"
            onClick={() => {
              setMenu(null);
              askAiRef.current?.();
            }}
          >
            {menu.name === null ? "Ask AI about this diagram" : `Ask AI about ${menu.name}`}
          </button>
        </div>
      )}
      {editor.pending === null ? null : (
        <div className="blocks-hint" role="status">
          Wiring from <strong>{editor.pending.block}</strong> · pick an input port · Esc cancels
        </div>
      )}
    </div>
  );
}
