/**
 * 画布编辑面（2D / 3D 双维）：只做"指针 → 命令"的翻译，文档语义全部在 useBlockEditor 里。
 *
 * 维度约定：
 * - 2D 用 Canvas 2D 渲染器；3D 用 WebGL 渲染器把同一份 RenderScene 挤成实体；
 * - 同一个 canvas 元素不能同时持有 2d 与 webgl 上下文，所以换维度用 key 重建元素；
 * - 拿不到可用 WebGL 时如实退回 2D 并禁用 3D 按钮，绝不画一张空图冒充 3D；
 * - 顶视（俯角 >= 87°）下 3D 的投影、命中、屏幕↔世界换算与 2D 逐像素等价，
 *   所以视口仍由 editor 单一持有，两个维度共用同一套交互与 LOD。
 *
 * 交互约定：
 * - 左键点端口 = 起线/落线（点击式，不画临时线，Esc 取消）；
 * - 左键拖块 = 移动（拖拽中指实时移动，抬手提交一条 move 补丁进撤销栈）；
 * - 左键拖空白 = 框选；空格/中键/右键拖 = 平移（3D 下沿地面轴）；滚轮 = 以指针为锚点连续缩放；
 * - 3D 下右键拖 = 绕地面轴轨道旋转（中键/空格仍平移，右键短按仍出菜单）；
 * - 双击有子图的块进入子图，双击空白适配全图；
 * - Ctrl/⌘ + K 打开命令面板（面板本体在页面层，画布只负责转交）；
 * - Esc 分级：先取消起线，再清空选择，都没有时退出沉浸画布（回到控制台）。
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { PointerEvent as ReactPointerEvent } from "react";

import { signalBranches } from "../../lib/blockdiagram/architecture";
import { childrenOf } from "../../lib/blockdiagram/doc";
import { resolveHotkey } from "../../lib/blockdiagram/hotkeys";
import { kindLabel } from "../../lib/blockdiagram/kinds";
import { Canvas2DRenderer } from "../../lib/blockdiagram/render/canvas2d";
import { netTitle } from "../../lib/blockdiagram/render/geometry";
import { paletteSignature, readPalette } from "../../lib/blockdiagram/render/palette";
import { WebGLRenderer, createWebGLRenderer } from "../../lib/blockdiagram/render/webgl";
import { TOP_PITCH_THRESHOLD } from "../../lib/gl/camera";
import type { Palette, RenderScene, Renderer } from "../../lib/blockdiagram/render/types";
import { clearSelection } from "../../lib/blockdiagram/selection";
import { SELECT_TOOL, placementOf, toolLabel, type CanvasTool } from "../../lib/blockdiagram/tools";
import type { Point, Rect } from "../../lib/blockdiagram/types";
import { screenToWorld, wheelZoomFactor, worldToScreen } from "../../lib/blockdiagram/viewport";
import { CanvasMinimap } from "./CanvasMinimap";
import type { BlockEditor } from "./useBlockEditor";

export type CanvasRegion = { rect: Rect; scope: string | null; blocks: string[]; nets: string[] };

interface BlockCanvasProps {
  readOnly?: boolean;
  region?: CanvasRegion | null;
  onRegion?: (region: CanvasRegion | null) => void;
  editor: BlockEditor;
  /** 当前画布工具：select 或放置某类块；放置后自动回到 select。 */
  tool: CanvasTool;
  onToolChange: (tool: CanvasTool) => void;
  /** 工具条/右键菜单的 "Ask AI"：切到右侧 AI 面板。 */
  onAskAi?: () => void;
  /** 右键菜单里的 "Edit in Inspector"。 */
  onInspect?: () => void;
  onSelectSignal?: () => void;
  onSelectPort?: (blockId: string, portId: string) => void;
  onOpenBlock?: (blockId: string) => boolean;
  /** Ctrl/Cmd+K：打开命令面板（面板本体由页面渲染）。 */
  onCommandPalette?: () => void;
  onOpenFlow?: (flow: "simulation" | "synthesis") => void;
  /** 无待办交互且无选中时按 Esc：退出沉浸画布，回到控制台。 */
  onExit?: () => void;
  /** 嵌入编辑器时仅在画布有焦点时截获快捷键。 */
  keyboardScope?: "window" | "canvas";
}

type DragState =
  | { mode: "pan"; start: Point; last: Point; button: number }
  | { mode: "move"; start: Point; origins: Array<{ block_id: string; x: number; y: number }> }
  | { mode: "orbit"; start: Point; last: Point; yawDeg: number; pitchDeg: number }
  | { mode: "marquee"; start: Point; current: Point; additive: boolean };

const PORT_SLACK = 6;
const CLICK_SLOP = 4;

/** 画布维度：2D 始终可用；3D 只在 WebGL 真能跑起来时进入，否则如实留在 2D。 */
type Dimension = "2d" | "3d";

const DIMENSION_KEY = "cda.canvas.dimension";
/** 每像素对应的角度（度）。太小转不动手，太大一晃就晕。 */
const ORBIT_DEG_PER_PIXEL = 0.4;
const MIN_PITCH = 8;
const ISO_VIEW = { yawDeg: 35, pitchDeg: 58 };
const TOP_VIEW = { yawDeg: 0, pitchDeg: 90 };

function readStoredDimension(): Dimension {
  try {
    return globalThis.localStorage?.getItem(DIMENSION_KEY) === "3d" ? "3d" : "2d";
  } catch {
    // 隐私模式 / SSR：读不到就当 2D，不假装记住了偏好。
    return "2d";
  }
}

/** 只在渲染器真的建起来之后落盘：存"实际在跑的维度"，下次挂载不会反复去试一个坏掉的 3D。 */
function rememberDimension(next: Dimension): void {
  try {
    globalThis.localStorage?.setItem(DIMENSION_KEY, next);
  } catch {
    // 隐私模式下存不下偏好，不影响本次切换，也不假装已保存。
  }
}

function clampPitch(pitchDeg: number): number {
  return Math.min(90, Math.max(MIN_PITCH, pitchDeg));
}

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

export function BlockCanvas({
  editor, tool, onToolChange, onAskAi, onInspect, onExit, onCommandPalette, onOpenFlow, keyboardScope = "window",
  region, onRegion, onSelectSignal, onSelectPort, onOpenBlock, readOnly = false,
}: BlockCanvasProps): JSX.Element {
  const readOnlyRef = useRef(readOnly);
  readOnlyRef.current = readOnly;
  const regionRef = useRef({ region, onRegion });
  regionRef.current = { region, onRegion };
  const areaDrag = useRef(false);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const rendererRef = useRef<Renderer | null>(null);
  // 3D 渲染器的额外能力（setView / panGroundByPixels / stats）只在 3D 分支里用。
  const glRef = useRef<WebGLRenderer | null>(null);
  const statsRef = useRef<HTMLSpanElement | null>(null);
  const sizeRef = useRef<{ width: number; height: number; dpr: number }>({ width: 0, height: 0, dpr: 1 });
  const editorRef = useRef(editor);
  editorRef.current = editor;
  const toolRef = useRef(tool);
  toolRef.current = tool;
  const toolChangeRef = useRef(onToolChange);
  toolChangeRef.current = onToolChange;
  const inspectRef = useRef(onInspect);
  inspectRef.current = onInspect;
  const selectSignalRef = useRef(onSelectSignal);
  selectSignalRef.current = onSelectSignal;
  const selectPortRef = useRef(onSelectPort);
  selectPortRef.current = onSelectPort;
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
  const [dimension, setDimension] = useState<Dimension>(readStoredDimension);
  const [view, setView] = useState(TOP_VIEW);
  // WebGL 被拒绝时记一笔，让按钮给出真实原因而不是一直"加载中"。
  const [glDenied, setGlDenied] = useState(false);
  // 轨道拖动的权威角度写在这里（每帧生效），state 只用于按钮态，避免拖动过程中反复重渲染。
  const cameraRef = useRef({ ...TOP_VIEW });
  const [menu, setMenu] = useState<{ x: number; y: number; blockId: string | null; netId: string | null; name: string | null } | null>(null);
  // 键盘监听是 [] 依赖的全局 effect，用 ref 读取当前菜单状态。
  const menuOpenRef = useRef(false);
  menuOpenRef.current = menu !== null;

  const { doc, scopeId, index, viewport, selection, hover, issues, style, showGrid, showNetNames } = editor;
  const signalTrace = useMemo(() => {
    const selected = selection.net === null ? undefined : doc.nets[selection.net];
    if (!selected) return null;
    const branches = signalBranches(doc, index, selected);
    return {
      nets: new Set(branches.map(branch => branch.id)),
      blocks: new Set([selected.from.block, ...branches.map(branch => branch.to.block)]),
    };
  }, [doc, index, selection.net]);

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
    if (tool.mode === "place") {
      return "copy";
    }
    if (tool.mode === "region") return "crosshair";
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
  }, [hover.block, hover.net, hover.port, panning, spaceHeld, tool.mode]);

  // 悬停提示：块名 + 类型 + 位宽；端口给出方向与位宽；连线给出网名与两端。
  const hoveredBlock = hover.block === null ? null : doc.blocks[hover.block] ?? null;
  const hoveredNet = hover.net === null ? null : doc.nets[hover.net] ?? null;
  const tooltipText = useMemo(() => {
    if (hover.port !== null) {
      const block = doc.blocks[hover.port.block];
      const port = block?.ports.find((candidate) => candidate.id === hover.port?.port);
      if (block !== undefined && port !== undefined) {
        const bits = port.rtl?.label ?? (port.width > 1 ? `${port.name}[${port.width - 1}:0]` : port.name);
        return `${block.name}.${bits} · ${port.rtl?.direction ?? port.direction} · ${port.width} bit`;
      }
    }
    if (hoveredBlock !== null) {
      const depth = hoveredBlock.depth === undefined ? "" : ` · depth ${hoveredBlock.depth}`;
      return `${hoveredBlock.name} · ${kindLabel(hoveredBlock.kind)} · w${hoveredBlock.width}${depth} · ${hoveredBlock.ports.length} ports`;
    }
    return hoveredNet === null ? null : netTitle(doc, hoveredNet);
  }, [doc, hover.port, hoveredBlock, hoveredNet]);

  // 渲染器生命周期。
  // 统计直写 DOM：3D 每帧都有新数字，走 setState 会形成"渲染→setState→重渲染"回环。
  const writeStats = useCallback((): void => {
    const span = statsRef.current;
    if (span === null) {
      return;
    }
    const gl = glRef.current;
    if (gl === null) {
      span.textContent = "";
      return;
    }
    const stats = gl.stats;
    span.textContent =
      `${stats.triangles.toLocaleString("en-US")} tris · ${stats.blocks} blocks · `
      + `${stats.nets} nets · ${stats.ports} ports`
      + (stats.skippedBlocks > 0 ? ` · ${stats.skippedBlocks} flattened` : "");
  }, []);

  const sceneFrom = useCallback(
    (): RenderScene => ({
      doc,
      scopeId,
      index,
      viewport,
      selection,
      signalTrace,
      hover,
      issues,
      style,
      palette,
      showGrid,
      showNetNames,
    }),
    [doc, scopeId, index, viewport, selection, signalTrace, hover, issues, style, palette, showGrid, showNetNames],
  );

  const pushFrame = useCallback((): void => {
    const renderer = rendererRef.current;
    if (renderer === null) {
      return;
    }
    const scene = sceneFrom();
    try {
      renderer.setScene(scene);
      renderer.flush();
    } catch {
      // 上下文跑中途丢了：退回 2D 继续可编辑，不把画布留在空白上假装还是 3D。
      if (renderer.kind === "webgl") {
        setGlDenied(true);
        setDimension("2d");
        return;
      }
      throw new Error("canvas 2d renderer failed to draw a frame");
    }
    writeStats();
  }, [sceneFrom, writeStats]);

  // 维度切换要立刻把同一份文档推给新建的渲染器，所以 effect 里读 ref。
  const pushFrameRef = useRef(pushFrame);
  pushFrameRef.current = pushFrame;

  useEffect(() => {
    const canvas = canvasRef.current;
    if (canvas === null) {
      return;
    }
    const { width, height, dpr } = sizeRef.current;
    if (dimension === "2d") {
      const renderer = new Canvas2DRenderer(canvas);
      rendererRef.current = renderer;
      glRef.current = null;
      if (width > 0 && height > 0) {
        renderer.setSize(width, height, dpr);
      }
      pushFrameRef.current();
      rememberDimension("2d");
      return () => {
        renderer.dispose();
        rendererRef.current = null;
      };
    }
    const renderer = createWebGLRenderer(canvas, { view: cameraRef.current });
    if (renderer === null) {
      // 建不起来：留在 2D。上面的 2D 分支会在下一次 effect 里把可用维度落盘。
      setGlDenied(true);
      setDimension("2d");
      return;
    }
    setGlDenied(false);
    rendererRef.current = renderer;
    glRef.current = renderer;
    if (width > 0 && height > 0) {
      renderer.setSize(width, height, dpr);
    }
    pushFrameRef.current();
    rememberDimension("3d");
    return () => {
      renderer.dispose();
      glRef.current = null;
      rendererRef.current = null;
    };
  }, [dimension]);

  // 尺寸跟随容器；首帧尺寸交给 editor 做一次自适应。
  useEffect(() => {
    const wrap = wrapRef.current;
    const canvas = canvasRef.current;
    if (wrap === null || canvas === null) {
      return;
    }
    const apply = (width: number, height: number): void => {
      const dpr = typeof window === "undefined" ? 1 : window.devicePixelRatio || 1;
      sizeRef.current = { width, height, dpr };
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
    pushFrame();
  }, [pushFrame]);

  /** 屏幕 → 文档世界：3D 取射线与地面（z=0）交点，2D 用视口公式；顶视下两者逐像素相同。 */
  const worldOfPoint = useCallback((point: Point): Point => {
    const gl = glRef.current;
    return gl === null ? screenToWorld(editorRef.current.viewport, point) : gl.screenToWorld(point);
  }, []);

  /** 拖拽平移：3D 沿地面轴（斜看时才是"抓住图纸"的方向），2D 沿屏幕轴。 */
  const panByDrag = useCallback((dx: number, dy: number): void => {
    const editorNow = editorRef.current;
    const gl = glRef.current;
    if (gl === null) {
      editorNow.panByScreen(dx, dy);
      return;
    }
    const next = gl.panGroundByPixels(dx, dy);
    if (next === null) {
      editorNow.panByScreen(dx, dy);
      return;
    }
    // 编辑器始终是唯一视口来源：把地面平移结果折算回屏幕增量再交回去。
    editorNow.panByScreen(next.x - editorNow.viewport.x, next.y - editorNow.viewport.y);
  }, []);

  /** 相机角度：ref 立即可用于渲染，state 只驱动按钮态。 */
  const applyView = useCallback((next: { yawDeg: number; pitchDeg: number }): void => {
    cameraRef.current = next;
    glRef.current?.setView(next);
    setView((prev) => (prev.yawDeg === next.yawDeg && prev.pitchDeg === next.pitchDeg ? prev : next));
  }, []);

  const chooseDimension = useCallback((next: Dimension): void => {
    if (next === "3d" && toolRef.current.mode === "region") {
      regionRef.current.onRegion?.(null);
      toolChangeRef.current(SELECT_TOOL);
    }
    setDimension(next);
  }, []);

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
      if (keyboardScope === "canvas") canvas.focus({ preventScroll: true });
      event.preventDefault();
      setMenu(null);

      // 3D 下右键拖 = 绕地面轴轨道旋转（与 Vivado 一致）；中键 / 空格 + 左键仍平移。
      const orbitIntent = glRef.current !== null && event.button === 2 && !spaceRef.current;
      if (orbitIntent) {
        dragRef.current = {
          mode: "orbit",
          start: point,
          last: point,
          yawDeg: cameraRef.current.yawDeg,
          pitchDeg: cameraRef.current.pitchDeg,
        };
        return;
      }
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
      areaDrag.current = false;
      if (toolRef.current.mode === "region") {
        if (!(renderer instanceof Canvas2DRenderer)) return;
        areaDrag.current = true;
        regionRef.current.onRegion?.(null);
        dragRef.current = { mode: "marquee", start: point, current: point, additive: false };
        setMarquee({ ...point, width: 0, height: 0 });
        return;
      }
      // 放置工具优先：点一下就在该位置落块（位置吸附网格、进撤销栈），随后回到选择。
      const placement = readOnlyRef.current ? null : placementOf(toolRef.current);
      if (placement !== null) {
        const world = worldOfPoint(point);
        editorNow.addBlockAt(placement.kind, world, placement.io);
        toolChangeRef.current(SELECT_TOOL);
        return;
      }
      const port = renderer.hitTestPort(point, PORT_SLACK);
      if (port !== null && !readOnlyRef.current) {
        editorNow.clickPort(port);
        return;
      }
      if (port !== null && selectPortRef.current) {
        editorNow.setSelection({ blocks: [port.block], net: null });
        selectPortRef.current(port.block, port.port);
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
        if (!readOnlyRef.current && ids.length > 0 && ids.includes(blockId)) {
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
        selectSignalRef.current?.();
        return;
      }
      dragRef.current = { mode: "marquee", start: point, current: point, additive: event.shiftKey };
      setMarquee({ x: point.x, y: point.y, width: 0, height: 0 });
      if (!event.shiftKey) {
        editorNow.setSelection(clearSelection());
      }
    },
    [keyboardScope, localPoint, worldOfPoint],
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
        panByDrag(dx, dy);
        return;
      }
      if (drag.mode === "orbit") {
        const yawDeg = drag.yawDeg + (point.x - drag.start.x) * ORBIT_DEG_PER_PIXEL;
        // 往上拖抬向俯视（pitch→90 即正上方），往下拖压向平视。
        const pitchDeg = clampPitch(drag.pitchDeg + (point.y - drag.start.y) * ORBIT_DEG_PER_PIXEL);
        drag.last = point;
        applyView({ yawDeg, pitchDeg });
        return;
      }
      if (drag.mode === "move") {
        // 位移用地面映射求差：顶视下等于 (Δscreen)/k，斜视下才是贴着图纸拖的方向。
        const from = worldOfPoint(drag.start);
        const to = worldOfPoint(point);
        const dx = to.x - from.x;
        const dy = to.y - from.y;
        editorRef.current.moveLive(
          drag.origins.map((origin) => ({ block_id: origin.block_id, x: origin.x + dx, y: origin.y + dy })),
        );
        return;
      }
      drag.current = point;
      setMarquee(normalizeRect({ x: drag.start.x, y: drag.start.y, width: point.x - drag.start.x, height: point.y - drag.start.y }));
    },
    [applyView, localPoint, panByDrag, scheduleHover, worldOfPoint],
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
      if (drag.mode === "pan" || drag.mode === "orbit") {
        // 右键短按（不拖动）= 上下文菜单；右键拖动在 2D 是平移、在 3D 是旋转。
        const moved = Math.abs(drag.last.x - drag.start.x) + Math.abs(drag.last.y - drag.start.y);
        const wantMenu = drag.mode === "orbit" || drag.button === 2;
        if (!readOnlyRef.current && moved < CLICK_SLOP && wantMenu) {
          const blockId = rendererRef.current?.hitTestBlock(drag.last, 0) ?? null;
          const netId = blockId === null ? rendererRef.current?.hitTestNet(drag.last, 4) ?? null : null;
          const doc = editorRef.current.doc;
          const net = netId === null ? null : doc.nets[netId] ?? null;
          const name = blockId !== null
            ? doc.blocks[blockId]?.name ?? null
            : net === null ? null : `${doc.blocks[net.from.block]?.name ?? net.from.block}.${net.from.port} → ${doc.blocks[net.to.block]?.name ?? net.to.block}.${net.to.port}`;
          if (blockId !== null) {
            editorRef.current.setSelection({ blocks: [blockId], net: null });
          } else if (netId !== null) {
            editorRef.current.setSelection({ blocks: [], net: netId });
          } else {
            editorRef.current.setSelection({ blocks: [], net: null });
          }
          setMenu({ x: drag.last.x, y: drag.last.y, blockId, netId, name });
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
      const topLeft = worldOfPoint({ x: rect.x, y: rect.y });
      const bottomRight = worldOfPoint({
        x: rect.x + rect.width,
        y: rect.y + rect.height,
      });
      const world = normalizeRect({ x: topLeft.x, y: topLeft.y,
        width: bottomRight.x - topLeft.x, height: bottomRight.y - topLeft.y });
      if (areaDrag.current) {
        areaDrag.current = false;
        const renderer = rendererRef.current;
        if (renderer instanceof Canvas2DRenderer) {
          regionRef.current.onRegion?.({ rect: world, scope: editorRef.current.scopeId, ...renderer.regionHits(world) });
        }
      } else {
        editorRef.current.selectInRect(world, drag.additive);
      }
    },
    [worldOfPoint],
  );

  const onPointerCancel = useCallback((): void => {
    dragRef.current = null;
    setMarquee(null);
    setPanning(false);
  }, []);

  const onDoubleClick = useCallback(
    (event: ReactPointerEvent<HTMLCanvasElement>): void => {
      if (toolRef.current.mode === "region") return;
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
      if (onOpenBlock?.(blockId)) return;
      if (childrenOf(editorNow.doc, blockId).length > 0) {
        editorNow.setScope(blockId);
      }
    },
    [localPoint, onOpenBlock],
  );

  // 滚轮 = 以指针为锚点连续缩放；非 passive，否则 preventDefault 无效（页面跟着滚）。
  // Ctrl/⌘ 不再改变语义：触控板捏合本来就会带上 ctrlKey，走同一条路径。
  useEffect(() => {
    const canvas = canvasRef.current;
    if (canvas === null) {
      return;
    }
    const onWheel = (event: WheelEvent): void => {
      event.preventDefault();
      // 只有纯横向增量（触控板左右滑 / Shift+滚轮）保留平移；纵向滚动一律缩放，
      // 否则光标下的内容会按固定步长被推走，而不是停在原地放大。
      if (event.deltaY === 0 && event.deltaX !== 0) {
        panByDrag(-event.deltaX, 0);
        return;
      }
      const factor = wheelZoomFactor(event.deltaY, event.deltaMode, canvas.clientHeight);
      editorRef.current.zoomBy(factor, localPoint(event.clientX, event.clientY));
    };
    canvas.addEventListener("wheel", onWheel, { passive: false });
    return () => canvas.removeEventListener("wheel", onWheel);
    // dimension 是必要的依赖：换维度会换掉 canvas 元素，原生监听必须重接到新节点。
  }, [dimension, localPoint, panByDrag]);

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
      if (keyboardScope === "canvas" && event.target !== canvasRef.current) return;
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
      if (readOnlyRef.current && (command === "undo" || command === "redo" || command === "delete"
        || command === "paste" || command === "duplicate")) {
        event.preventDefault();
        return;
      }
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
          if (toolRef.current.mode === "region" || regionRef.current.region) {
            event.preventDefault();
            dragRef.current = null;
            areaDrag.current = false;
            setMarquee(null);
            regionRef.current.onRegion?.(null);
            toolChangeRef.current(SELECT_TOOL);
            break;
          }
          // 分级退出：放置工具 → 起线 → 选中/菜单 → 回控制台。
          if (toolRef.current.mode === "place") {
            toolChangeRef.current(SELECT_TOOL);
            break;
          }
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
  }, [keyboardScope]);

  const marqueeStyle =
    marquee === null
      ? undefined
      : { left: `${marquee.x}px`, top: `${marquee.y}px`, width: `${marquee.width}px`, height: `${marquee.height}px` };

  useEffect(() => {
    if (tool.mode === "region" && dimension !== "2d") setDimension("2d");
  }, [tool.mode, dimension]);

  const regionStart = region ? worldToScreen(viewport, region.rect) : null;
  const is3D = dimension === "3d";
  const isTopDown = view.pitchDeg >= TOP_PITCH_THRESHOLD;
  const rotateBy = (deltaDeg: number): void => {
    applyView({ yawDeg: cameraRef.current.yawDeg + deltaDeg, pitchDeg: cameraRef.current.pitchDeg });
  };

  return (
    <div className="blocks-canvas-wrap" ref={wrapRef} data-testid="blocks-canvas-wrap">
      <canvas
        // 同一个 canvas 不能同时持有 2d 与 webgl 上下文，换维度必须重建元素。
        key={dimension}
        ref={canvasRef}
        className="blocks-canvas"
        data-testid="blocks-canvas"
        tabIndex={keyboardScope === "canvas" ? 0 : undefined}
        aria-label={keyboardScope === "canvas" ? "Block diagram canvas" : undefined}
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
      {!is3D && region && regionStart && !marquee ? <div className="blocks-marquee" data-testid="rtl-active-region"
        style={{ left: regionStart.x, top: regionStart.y, width: region.rect.width * viewport.k, height: region.rect.height * viewport.k }}
        aria-hidden="true" /> : null}
      <div className="blocks-viewbar" role="group" aria-label="Canvas view mode">
        <button
          type="button"
          className={`blocks-view-btn${is3D ? "" : " is-active"}`}
          aria-pressed={!is3D}
          title="Flat 2D editor"
          onClick={() => chooseDimension("2d")}
        >
          2D
        </button>
        <button
          type="button"
          className={`blocks-view-btn${is3D ? " is-active" : ""}`}
          aria-pressed={is3D}
          disabled={glDenied}
          title={
            glDenied
              ? "WebGL is unavailable in this browser, so the canvas stays in 2D"
              : "Extrude blocks, ports and wires into 3D (WebGL)"
          }
          onClick={() => chooseDimension("3d")}
        >
          3D
        </button>
        {is3D ? (
          <>
            <span className="blocks-viewbar-sep" aria-hidden="true" />
            <button
              type="button"
              className={`blocks-view-btn${isTopDown ? " is-active" : ""}`}
              aria-pressed={isTopDown}
              title="Look straight down: matches the 2D editor pixel for pixel"
              onClick={() => applyView(TOP_VIEW)}
            >
              Top
            </button>
            <button
              type="button"
              className={`blocks-view-btn${!isTopDown && view.pitchDeg === ISO_VIEW.pitchDeg ? " is-active" : ""}`}
              title="Tilted isometric view of the extruded blocks"
              onClick={() => applyView(ISO_VIEW)}
            >
              Iso
            </button>
            <button
              type="button"
              className="blocks-view-btn"
              aria-label="Rotate the view left"
              title="Rotate left"
              onClick={() => rotateBy(-30)}
            >
              ⟲
            </button>
            <button
              type="button"
              className="blocks-view-btn"
              aria-label="Rotate the view right"
              title="Rotate right"
              onClick={() => rotateBy(30)}
            >
              ⟳
            </button>
          </>
        ) : null}
        <span ref={statsRef} className="blocks-viewbar-stats mono" aria-live="off" />
      </div>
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
        {is3D
          ? "Pan: middle-drag or Space+drag · Rotate: right-drag · Zoom: wheel at pointer · Fit: F"
          : "Pan: right/middle-drag or Space+drag · Zoom: wheel at pointer · Fit: F"}
      </div>
      {menu === null ? null : (
        <div
          className="blocks-context-menu"
          role="menu"
          style={{ left: `${menu.x}px`, top: `${menu.y}px` }}
        >
          {menu.blockId === null ? null : (
            <>
              <p className="blocks-context-heading">{menu.name}</p>
              <button
                type="button"
                role="menuitem"
                className="link-button"
                onClick={() => {
                  setMenu(null);
                  editorRef.current.centerOnBlock(menu.blockId ?? "");
                }}
              >
                Locate on canvas
              </button>
              <button
                type="button"
                role="menuitem"
                className="link-button"
                onClick={() => {
                  editorRef.current.copySelection();
                  setMenu(null);
                }}
              >
                Copy block
              </button>
              <button
                type="button"
                role="menuitem"
                className="link-button"
                onClick={() => {
                  editorRef.current.duplicateSelection();
                  setMenu(null);
                }}
              >
                Duplicate block
              </button>
              <button
                type="button"
                role="menuitem"
                className="link-button"
                onClick={() => {
                  setMenu(null);
                  inspectRef.current?.();
                }}
              >
                Edit in Inspector
              </button>
              <button
                type="button"
                role="menuitem"
                className="link-button is-danger"
                onClick={() => {
                  setMenu(null);
                  editorRef.current.deleteSelection();
                }}
              >
                Delete block
              </button>
            </>
          )}
          {menu.netId !== null ? (
            <>
              <p className="blocks-context-heading">Connection</p>
              <button type="button" role="menuitem" className="link-button" onClick={() => {
                editorRef.current.centerOnNet(menu.netId ?? "");
                setMenu(null);
              }}>Locate connection</button>
              <button type="button" role="menuitem" className="link-button" onClick={() => {
                setMenu(null);
                inspectRef.current?.();
              }}>Inspect connection</button>
              <button type="button" role="menuitem" className="link-button is-danger" onClick={() => {
                editorRef.current.removeNet(menu.netId ?? "");
                setMenu(null);
              }}>Delete connection</button>
            </>
          ) : null}
          {menu.blockId === null && menu.netId === null ? (
            <>
              <p className="blocks-context-heading">Canvas</p>
              <button type="button" role="menuitem" className="link-button" onClick={() => {
                editorRef.current.paste();
                setMenu(null);
              }}>Paste</button>
              <button type="button" role="menuitem" className="link-button" onClick={() => {
                editorRef.current.selectAll();
                setMenu(null);
              }}>Select all blocks</button>
              <button type="button" role="menuitem" className="link-button" onClick={() => {
                editorRef.current.fitToContent();
                setMenu(null);
              }}>Fit diagram to view</button>
            </>
          ) : null}
          {menu.blockId !== null && childrenOf(editor.doc, menu.blockId).length > 0 ? (
            <button type="button" role="menuitem" className="link-button" onClick={() => {
              editorRef.current.toggleCollapsed(menu.blockId ?? "");
              setMenu(null);
            }}>Toggle subgraph visibility</button>
          ) : null}
          <div className="blocks-context-separator" role="separator" />
          {onOpenFlow ? <>
            <button type="button" role="menuitem" className="link-button" onClick={() => {
              setMenu(null); onOpenFlow("simulation");
            }}>Open design simulation</button>
            <button type="button" role="menuitem" className="link-button" onClick={() => {
              setMenu(null); onOpenFlow("synthesis");
            }}>Open synthesis / ORFS flow</button>
            <div className="blocks-context-separator" role="separator" />
          </> : null}
          <button type="button" role="menuitem" className="link-button" disabled={!editor.canUndo} onClick={() => {
            editorRef.current.undo();
            setMenu(null);
          }}>Undo</button>
          <button type="button" role="menuitem" className="link-button" disabled={!editor.canRedo} onClick={() => {
            editorRef.current.redo();
            setMenu(null);
          }}>Redo</button>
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
      {tool.mode === "place" ? (
        <div className="blocks-placement-hint" role="status">
          Click the canvas to place <strong>{toolLabel(tool)}</strong> · Esc returns to Select
        </div>
      ) : null}
      <CanvasMinimap editor={editor} />
    </div>
  );
}
