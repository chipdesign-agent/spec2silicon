/**
 * 渲染层契约：Renderer 只消费状态，不持有业务逻辑。
 *
 * Canvas 2D 是当前实现；WebGL 只留接口位。所有几何量（块尺寸、引脚长度、
 * 线宽、字号）来自 `metrics.ts`，所有颜色来自设计令牌（CSS 变量）读出的 Palette，
 * 组件与渲染代码里不出现色值字面量。
 */
import type { ModuleKind, PortDirection } from "../../rtlDesign";
import type { SceneIndex } from "../spatial";
import type {
  CanvasDoc,
  CanvasIssue,
  Point,
  Rect,
  Selection,
  Viewport,
} from "../types";

export type SymbolStyle = "card" | "schematic";
export type RendererKind = "canvas2d" | "webgl";

export interface Palette {
  background: string;
  panel: string;
  grid: string;
  gridMajor: string;
  blockFill: string;
  blockStroke: string;
  titleFill: string;
  text: string;
  textMuted: string;
  wire: string;
  wireClock: string;
  wireReset: string;
  bus: string;
  accent: string;
  selection: string;
  error: string;
  warning: string;
  /** 按块类型配色；缺令牌时回退到 blockFill/blockStroke。 */
  kind: Record<ModuleKind, { fill: string; stroke: string }>;
  fontUi: string;
  fontMono: string;
}

export interface PortHit {
  block: string;
  port: string;
  direction: PortDirection;
  /** 端口在世界坐标里的锚点（引脚外端）。 */
  point: Point;
}

export interface HoverState {
  block: string | null;
  net: string | null;
  port: PortHit | null;
}

export interface RenderScene {
  doc: CanvasDoc;
  scopeId: string | null;
  index: SceneIndex;
  viewport: Viewport;
  selection: Selection;
  signalTrace?: { nets: ReadonlySet<string>; blocks: ReadonlySet<string> } | null;
  hover: HoverState;
  issues: readonly CanvasIssue[];
  style: SymbolStyle;
  palette: Palette;
  showGrid: boolean;
  /** 长连线/扇出上可选显示网名（默认由编辑器工具栏控制）。 */
  showNetNames: boolean;
}

export interface Renderer {
  readonly kind: RendererKind;
  setScene(scene: RenderScene): void;
  setSize(cssWidth: number, cssHeight: number, dpr: number): void;
  /** 标记需要重绘；真正绘制由 rAF 合批后的 `flush` 完成。 */
  invalidate(region?: Rect): void;
  /** 立即绘制一帧（测试与首帧使用）。 */
  flush(): void;
  /** 屏幕坐标（CSS px）命中测试；slack 也是屏幕像素。 */
  hitTestBlock(screen: Point, slack?: number): string | null;
  hitTestNet(screen: Point, slack?: number): string | null;
  hitTestPort(screen: Point, slack?: number): PortHit | null;
  screenToWorld(screen: Point): Point;
  worldToScreen(world: Point): Point;
  dispose(): void;
}

export interface RendererFactory {
  (canvas: HTMLCanvasElement | null): Renderer | null;
}

export function emptyHover(): HoverState {
  return { block: null, net: null, port: null };
}
