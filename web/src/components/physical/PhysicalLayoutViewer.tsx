/**
 * 3D 物理版图查看器（画布宿主 + 交互）。
 *
 * 只负责「design → PhysicalViewer → 像素」这一段：几何构建、相机、拾取全在
 * `lib/physical/physicalViewer.ts`（纯 TS，可单测），这里只接 DOM 事件。
 * 显示参数（层可见性、zScale、高亮网络、选中集）由父级持有并回传，层面板与画布
 * 因此永远读同一份状态。
 *
 * 交互约定（与专业版图工具一致）：
 * - 左键拖 = 平移，右键/中键拖 = 轨道旋转，滚轮 = 以光标为锚点缩放；
 * - 左键单击（未按住拖动）= 拾取该像素下最靠上的形状；Alt+ 单击 = 列出叠层候选；
 * - 双击 = 适配全图；`Top / Iso / Front / Side` 预设切视角并重新取景；
 * - 无 WebGL 时如实显示「3D 不可用」，不画占位图冒充（见 `PhysicalViewer.create`）。
 *
 * 性能口径：几何只在 design / 显示参数变化时重建；拖拽与缩放只动相机。
 * 每帧的相机读数直接写进 DOM 节点，避免 pointermove 触发整棵 React 子树重渲染。
 */
import { useCallback, useEffect, useRef, useState } from "react";
import type { PointerEvent as ReactPointerEvent, ReactNode } from "react";

import { paletteSignature, readPalette } from "../../lib/blockdiagram/render/palette";
import { TOP_PITCH_THRESHOLD, type CameraPresetName } from "../../lib/gl/camera";
import type { LayerRegistry } from "../../lib/physical/layers";
import type { PhysicalBBox, PhysicalDesign } from "../../lib/physical/model";
import { autoZScale, designExtent } from "../../lib/physical/physicalScene";
import {
  PhysicalViewer,
  type PhysicalPick,
  type PhysicalViewerState,
  type PhysicalViewerStats,
} from "../../lib/physical/physicalViewer";
import { useT } from "../../i18n/I18nContext";

const PRESETS: readonly CameraPresetName[] = ["top", "iso", "front", "side"];

/** 判定「这是拖动而不是点击」的位移阈值（px）：与块画布同一手感。 */
const DRAG_THRESHOLD_PX = 4;

const Z_SCALE_MIN = 0.25;
const Z_SCALE_MAX = 4;

/** 只在画面数字真的变化时上报，避免每帧把父组件拽进重渲染。 */
function statsKey(stats: PhysicalViewerStats): string {
  const scene = stats.scene;
  const drawn = stats.drawn;
  return [
    stats.status, stats.built, stats.buildMs,
    scene === null ? "-" : `${scene.shapes}/${scene.drawn}/${scene.skippedShapes}/${scene.belowResolution}/${scene.instanced}/${scene.simplified}/${scene.degenerate}/${scene.centerLines}/${scene.labels}/${scene.layers}/${scene.zScale.toFixed(3)}`,
    drawn === null ? "-" : `${drawn.triangles}/${drawn.segments}/${drawn.labels}/${drawn.droppedLabels}/${drawn.pickables}`,
  ].join("|");
}

function integerText(value: number): string {
  if (!Number.isFinite(value)) return "—";
  return Math.round(value).toLocaleString("en-US");
}

function cameraText(stats: PhysicalViewerStats): string {
  const { x, y, zoom, pitchDeg } = stats.camera;
  const view = pitchDeg >= TOP_PITCH_THRESHOLD ? "top" : `${pitchDeg.toFixed(0)}°`;
  const scene = stats.scene;
  const detail = scene?.skippedShapes
    ? ` · LOD ${integerText(scene.drawn)}/${integerText(scene.drawn + scene.skippedShapes)}`
    : "";
  return `x ${integerText(x)} dbu · y ${integerText(y)} dbu · ${zoom < 0.001 ? zoom.toExponential(2) : zoom.toFixed(4)}× · ${view}${detail}`;
}

function fallbackFrame(): (callback: FrameRequestCallback) => number {
  if (typeof requestAnimationFrame === "function") {
    return (callback) => requestAnimationFrame(callback);
  }
  return (callback) => setTimeout(() => callback(Date.now()), 16) as unknown as number;
}

export function PhysicalLayoutViewer({
  design, state, onStateChange, registry, loading = false, height = 460, fill = false, fitOnDesignChange = true,
  onBox, onPick, onPickStack, onStats, onViewportChange, tools, onMeasurePoint, measurePoints = [], resetViewToken = 0,
}: {
  design: PhysicalDesign | null;
  state: PhysicalViewerState;
  onStateChange: (patch: Partial<PhysicalViewerState>) => void;
  registry?: LayerRegistry;
  /** 字节还在下载：此时画布区显示进度而不是「没有版图」。 */
  loading?: boolean;
  height?: number;
  fill?: boolean;
  /** Tile refreshes preserve the camera; a new artifact still fits the full layout. */
  fitOnDesignChange?: boolean;
  onPick?: (pick: PhysicalPick | null) => void;
  onPickStack?: (picks: PhysicalPick[]) => void;
  onStats?: (stats: PhysicalViewerStats) => void;
  /** Fired after camera motion settles. Large DEF views use this to request just the visible tiles. */
  onViewportChange?: (viewport: PhysicalBBox, zoom: number) => void;
  tools?: ReactNode;
  /** Present while measuring. Null means the current view cannot intersect the XY plane. */
  onBox?: (box:import("../../lib/physical/model").PhysicalBBox|null)=>void;
  onMeasurePoint?: (point: { x: number; y: number } | null) => void;
  measurePoints?: readonly { x: number; y: number }[];
  resetViewToken?: number;
}) {
  const t = useT();
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const viewerRef = useRef<PhysicalViewer | null>(null);
  const readoutRef = useRef<HTMLSpanElement | null>(null);
  const cursorRef = useRef<HTMLSpanElement | null>(null);
  const measureOverlayRef = useRef<SVGSVGElement | null>(null);
  const measurePointsRef = useRef(measurePoints);
  measurePointsRef.current = measurePoints;
  const onStatsRef = useRef(onStats);
  const onViewportRef = useRef(onViewportChange);
  const viewportTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const lastViewportKeyRef = useRef("");
  const onPickRef = useRef(onPick);
  const onPickStackRef = useRef(onPickStack);
  const lastStatsKey = useRef<string>("");
  const [unsupported, setUnsupported] = useState(false);

  onStatsRef.current = onStats;
  onViewportRef.current = onViewportChange;
  onPickRef.current = onPick;
  onPickStackRef.current = onPickStack;

  const report = useCallback((): void => {
    const viewer = viewerRef.current;
    if (viewer === null) {
      return;
    }
    const stats = viewer.stats();
    // 相机每帧都变：写 DOM，不进 React。
    if (readoutRef.current !== null) {
      readoutRef.current.textContent = cameraText(stats);
    }
    const overlay = measureOverlayRef.current;
    if (overlay) {
      const projected = measurePointsRef.current.map((point) => viewer.projectMeasurePoint(point));
      overlay.querySelectorAll("circle").forEach((circle, index) => {
        const point = projected[index];
        circle.setAttribute("visibility", point ? "visible" : "hidden");
        if (point) { circle.setAttribute("cx", String(point.x)); circle.setAttribute("cy", String(point.y)); }
      });
      const line = overlay.querySelector("line");
      if (line) {
        const [a, b] = projected;
        line.setAttribute("visibility", a && b ? "visible" : "hidden");
        if (a && b) for (const [key, value] of Object.entries({ x1: a.x, y1: a.y, x2: b.x, y2: b.y })) {
          line.setAttribute(key, String(value));
        }
      }
    }
    const key = statsKey(stats);
    if (key !== lastStatsKey.current) {
      lastStatsKey.current = key;
      onStatsRef.current?.(stats);
    }
    if (!onViewportRef.current) {
      lastViewportKeyRef.current = "";
      return;
    }
    const viewportKey = [
      Math.round(stats.viewport.minX), Math.round(stats.viewport.minY),
      Math.round(stats.viewport.maxX), Math.round(stats.viewport.maxY),
      Math.round(stats.camera.zoom * 1_000_000),
    ].join(":");
    if (viewportKey !== lastViewportKeyRef.current) {
      lastViewportKeyRef.current = viewportKey;
      if (viewportTimerRef.current !== null) clearTimeout(viewportTimerRef.current);
      const viewport = stats.viewport;
      const zoom = stats.camera.zoom;
      viewportTimerRef.current = setTimeout(() => {
        viewportTimerRef.current = null;
        onViewportRef.current?.(viewport, zoom);
      }, 160);
    }
  }, []);

  useEffect(() => () => {
    if (viewportTimerRef.current !== null) clearTimeout(viewportTimerRef.current);
  }, []);

  // 建立/销毁 WebGL 上下文。registry 变化不重建上下文，只换 design（由下一个 effect 触发）。
  useEffect(() => {
    const canvas = canvasRef.current;
    if (canvas === null) {
      return;
    }
    const schedule = fallbackFrame();
    const viewer = PhysicalViewer.create(canvas, {
      registry,
      requestFrame: (callback) => schedule((time) => {
        callback(time);
        report();
      }),
    });
    if (viewer === null) {
      setUnsupported(true);
      return;
    }
    setUnsupported(false);
    viewerRef.current = viewer;
    // 背景来自主题令牌：首次读取 + 主题属性变化后按指纹比对再更新，不硬编码色值。
    const themeRef = { current: "" };
    const applyTheme = (): void => {
      const palette = readPalette(canvas);
      const signature = paletteSignature(palette);
      if (signature === themeRef.current) {
        return;
      }
      themeRef.current = signature;
      viewer.setBackgroundColor(palette.background);
      viewer.invalidate();
    };
    applyTheme();
    let observer: MutationObserver | null = null;
    if (typeof MutationObserver !== "undefined" && typeof document !== "undefined") {
      observer = new MutationObserver(applyTheme);
      observer.observe(document.documentElement, {
        attributes: true, attributeFilter: ["class", "style", "data-theme"],
      });
    }
    return () => {
      observer?.disconnect();
      viewer.dispose();
      viewerRef.current = null;
    };
  }, [registry, report]);

  // design / 显示参数变化：交给控制器判定要不要重建几何，然后排一帧。
  useEffect(() => {
    const viewer = viewerRef.current;
    if (viewer === null) {
      return;
    }
    viewer.setDesign(design, fitOnDesignChange);
  }, [design, fitOnDesignChange]);

  useEffect(() => {
    const viewer = viewerRef.current;
    if (viewer === null) return;
    viewer.setState(state);
  }, [state]);

  useEffect(() => {
    if (resetViewToken > 0) viewerRef.current?.applyPreset("iso");
  }, [resetViewToken]);

  useEffect(() => { viewerRef.current?.invalidate(); }, [measurePoints]);

  // 尺寸跟随容器；canvas 的 drawingBuffer 必须与 CSS 尺寸一致，否则拾取坐标会偏。
  useEffect(() => {
    const wrap = wrapRef.current;
    const viewer0 = viewerRef.current;
    if (wrap === null || viewer0 === null) {
      return;
    }
    const apply = (): void => {
      viewerRef.current?.invalidate();
    };
    if (typeof ResizeObserver === "undefined") {
      return;
    }
    const observer = new ResizeObserver(apply);
    observer.observe(wrap);
    return () => observer.disconnect();
  }, [unsupported]);

  const localPoint = (event: { clientX: number; clientY: number }): { x: number; y: number } => {
    const canvas = canvasRef.current;
    if (canvas === null) {
      return { x: 0, y: 0 };
    }
    const rect = canvas.getBoundingClientRect();
    return { x: event.clientX - rect.left, y: event.clientY - rect.top };
  };

  const boxStart=useRef<{x:number;y:number}|null>(null);
  const rectRef=useRef<HTMLDivElement>(null);
  const dragRef = useRef<{ pointer: number; button: number; lastX: number; lastY: number; moved: number } | null>(null);

  const handlePointerDown = (event: ReactPointerEvent<HTMLCanvasElement>): void => {
    const viewer = viewerRef.current;
    if (viewer === null) {
      return;
    }
    event.currentTarget.setPointerCapture?.(event.pointerId);
    boxStart.current=onBox&&event.button===0?localPoint(event):null;
    dragRef.current = {
      pointer: event.pointerId, button: event.button,
      lastX: event.clientX, lastY: event.clientY, moved: 0,
    };
  };

  const handlePointerMove = (event: ReactPointerEvent<HTMLCanvasElement>): void => {
    const viewer = viewerRef.current;
    if (viewer === null) {
      return;
    }
    const drag = dragRef.current;
    if (drag === null || drag.pointer !== event.pointerId) {
      // 没按住：只更新光标处的数据库坐标读数（纯数学，不重建任何东西）。
      const point = localPoint(event);
      if (cursorRef.current !== null) {
        const dbu = viewer.screenToDbu(point);
        cursorRef.current.textContent = `↗ ${integerText(dbu.x)}, ${integerText(dbu.y)} dbu · ${[dbu.x,dbu.y].map(v=>(v*(design?.units.dbuInMicrons??1)).toFixed(3)).join(", ")} µm`;
      }
      return;
    }
    if(boxStart.current&&onBox&&rectRef.current){
      const a=boxStart.current,b=localPoint(event);
      Object.assign(rectRef.current.style,{display:"block",left:Math.min(a.x,b.x)+"px",top:Math.min(a.y,b.y)+"px",width:Math.abs(a.x-b.x)+"px",height:Math.abs(a.y-b.y)+"px"});
      return;
    }
    const dx = event.clientX - drag.lastX;
    const dy = event.clientY - drag.lastY;
    drag.lastX = event.clientX;
    drag.lastY = event.clientY;
    drag.moved += Math.abs(dx) + Math.abs(dy);
    if (drag.button === 0) {
      viewer.panByPixels(dx, dy);
    } else {
      viewer.orbitByPixels(dx, dy);
    }
  };

  const handlePointerUp = (event: ReactPointerEvent<HTMLCanvasElement>): void => {
    const viewer = viewerRef.current;
    const drag = dragRef.current;
    dragRef.current = null;
    if (viewer === null || drag === null) {
      return;
    }
    event.currentTarget.releasePointerCapture?.(drag.pointer);
    if(rectRef.current)rectRef.current.style.display="none";
    if(boxStart.current&&onBox){
      const a=viewer.measurePlanePoint(boxStart.current),b=viewer.measurePlanePoint(localPoint(event));
      boxStart.current=null;
      if(!a||!b)onBox(null);
      else if(a.x!==b.x&&a.y!==b.y)onBox({minX:Math.min(a.x,b.x),maxX:Math.max(a.x,b.x),minY:Math.min(a.y,b.y),maxY:Math.max(a.y,b.y)});
      return;
    }
    if (drag.moved > DRAG_THRESHOLD_PX || drag.button !== 0) {
      return;
    }
    const point = localPoint(event);
    if (onMeasurePoint && !event.altKey && design !== null) {
      onMeasurePoint(viewer.measurePlanePoint(point));
      return;
    }
    if (event.altKey) {
      onPickStackRef.current?.(viewer.pickStack(point));
      return;
    }
    onPickRef.current?.(viewer.pickAt(point));
  };

  // 滚轮：必须是非 passive 监听，否则 `preventDefault` 无效（页面会跟着一起滚）。
  useEffect(() => {
    const canvas = canvasRef.current;
    if (canvas === null || unsupported) {
      return;
    }
    if (typeof canvas.addEventListener !== "function") {
      return;
    }
    const onWheel = (event: WheelEvent): void => {
      const viewer = viewerRef.current;
      if (viewer === null) {
        return;
      }
      event.preventDefault();
      const factor = event.deltaY < 0 ? 1.12 : 1 / 1.12;
      viewer.zoomBy(factor, localPoint(event));
    };
    canvas.addEventListener("wheel", onWheel, { passive: false });
    return () => canvas.removeEventListener("wheel", onWheel);
  }, [unsupported]);

  const zScale = state.zScale ?? (design === null ? 1 : autoZScale(designExtent(design)));
  const displayOptions = <div className="row wrap physical-display-options">
        <label className="row" style={{ gap: "4px" }}>
          <span className="muted">{t("phys.view.zScale")}</span>
          <input
            type="range"
            min={Z_SCALE_MIN}
            max={Z_SCALE_MAX}
            step={0.05}
            value={zScale}
            disabled={unsupported || design === null}
            onChange={(event) => onStateChange({ zScale: Number(event.target.value) })}
          />
          <span style={{ fontFamily: "ui-monospace, monospace" }}>{zScale.toFixed(2)}×</span>
          <button
            type="button"
            disabled={state.zScale === null}
            onClick={() => onStateChange({ zScale: null })}
            title={t("phys.view.zScaleAutoHint")}
          >
            {t("phys.view.zScaleAuto")}
          </button>
        </label>
        <label className="row" style={{ gap: "4px" }}>
          <input
            type="checkbox"
            checked={state.showPlacementRows}
            onChange={(event) => onStateChange({ showPlacementRows: event.target.checked })}
          />
          {t("phys.view.rows")}
        </label>
        <label className="row" style={{ gap: "4px" }}>
          <input
            type="checkbox"
            checked={state.showPortLabels}
            onChange={(event) => onStateChange({ showPortLabels: event.target.checked })}
          />
          {t("phys.view.labels")}
        </label>
  </div>;

  return (
    <div className={fill ? "physical-viewer is-fill" : "stack"} style={{ gap: "6px" }}>
      <div className="row" style={{ gap: "6px", alignItems: "center", flexWrap: "wrap", fontSize: "0.75rem" }}>
        <span className="muted">{t("phys.view.preset")}</span>
        {PRESETS.map((preset) => (
          <button key={preset} type="button" className={fill ? "button small" : undefined}
            disabled={unsupported || design === null} onClick={() => viewerRef.current?.applyPreset(preset)}>
            {t(`phys.view.preset.${preset}`)}
          </button>
        ))}
        <button type="button" className={fill ? "button small" : undefined}
          disabled={unsupported || design === null} onClick={() => viewerRef.current?.fit()}>
          {t("phys.view.fit")}
        </button>
        {fill ? <details className="physical-view-options">
          <summary>{t("physical.workbench.viewOptions")}</summary>
          {displayOptions}
        </details> : displayOptions}
        {tools}
      </div>

      <div
        ref={wrapRef}
        style={{
          position: "relative", height: fill ? undefined : height, minWidth: 0, minHeight: 0,
          border: "1px solid var(--border)", borderRadius: "8px", overflow: "hidden",
          background: "var(--surface-alt)",
        }}
      >
        {unsupported ? (
          <div style={{ position: "absolute", inset: 0, display: "grid", placeItems: "center", padding: "16px", textAlign: "center" }}>
            <p className="muted" style={{ margin: 0, fontSize: "0.8125rem" }}>{t("phys.view.unavailable")}</p>
          </div>
        ) : (
          <canvas
            ref={canvasRef}
            aria-label={t("phys.view.canvasLabel")}
            tabIndex={design === null ? -1 : 0}
            style={{ display: "block", width: "100%", height: "100%", touchAction: "none", cursor: onBox || onMeasurePoint ? "crosshair" : "grab" }}
            onPointerDown={handlePointerDown}
            onPointerMove={handlePointerMove}
            onPointerUp={handlePointerUp}
            onPointerCancel={() => { dragRef.current = null; boxStart.current=null; if(rectRef.current)rectRef.current.style.display="none"; }}
            onDoubleClick={() => viewerRef.current?.fit()}
            onContextMenu={(event) => event.preventDefault()}
          />
        )}
        {onBox&&<div ref={rectRef} style={{display:"none",position:"absolute",pointerEvents:"none",border:"1px solid #84b3dd",background:"#84b3dd22"}}/>}
        {measurePoints.length > 0 ? <svg ref={measureOverlayRef} aria-hidden="true"
          style={{ position: "absolute", inset: 0, width: "100%", height: "100%", pointerEvents: "none", color: "#f4bd52" }}>
          <line visibility="hidden" stroke="currentColor" strokeWidth="1.5" strokeDasharray="5 3" />
          {measurePoints.map((_, index) => <circle key={index} visibility="hidden" r="4" fill="currentColor" stroke="#171717" />)}
        </svg> : null}
        {design === null ? (
          <div style={{ position: "absolute", inset: 0, display: "grid", placeItems: "center", pointerEvents: "none" }}>
            <p className="muted" style={{ margin: 0, fontSize: "0.8125rem" }}>
              {loading ? t("phys.view.loading") : t("phys.view.noDesign")}
            </p>
          </div>
        ) : null}
        <span
          style={{
            position: "absolute", left: "8px", bottom: "6px", pointerEvents: "none",
            fontFamily: "ui-monospace, monospace", fontSize: "0.6875rem",
            background: "var(--surface)", padding: "1px 6px", borderRadius: "4px",
          }}
        >
          <span ref={readoutRef}>—</span>
          <span className="muted"> · </span>
          <span ref={cursorRef}>—</span>
        </span>
      </div>

      <p className="muted" style={{ margin: 0, fontSize: "0.6875rem" }}>{t("phys.view.hint")}</p>
    </div>
  );
}
