/**
 * 调色板：运行时从设计令牌（CSS 变量）读取，交给渲染器使用。
 *
 * 组件与渲染代码不出现色值字面量；令牌缺失时回退到 CSS 系统色
 * （Canvas / CanvasText / GrayText / Highlight），深浅主题由令牌自己切换。
 * 原理图风格：连线与引脚保持单色，方框用 `--kind-*` 令牌着色并带类型角标，
 * 门/Mux 保持单色标准轮廓；选中/错误/时钟/复位另有专用色。
 */
import type { ModuleKind } from "../../rtlDesign";
import type { Palette } from "./types";

const KINDS: readonly ModuleKind[] = [
  "io",
  "register",
  "counter",
  "mux",
  "alu",
  "logic",
  "fifo",
  "memory",
];

function stylesOf(target: Element | null): CSSStyleDeclaration | null {
  if (target === null) {
    return null;
  }
  const view = target.ownerDocument?.defaultView;
  if (view === null || view === undefined || typeof view.getComputedStyle !== "function") {
    return null;
  }
  return view.getComputedStyle(target);
}

export function readPalette(target?: Element | null): Palette {
  let resolved = target ?? null;
  if (resolved === null && typeof document !== "undefined") {
    resolved = document.documentElement;
  }
  const style = stylesOf(resolved);
  const read = (...names: string[]): string => {
    if (style === null) {
      return "";
    }
    for (const name of names) {
      const value = style.getPropertyValue(name).trim();
      if (value !== "") {
        return value;
      }
    }
    return "";
  };
  const fallback = (value: string, alternate: string): string =>
    value === "" ? alternate : value;

  const text = fallback(read("--text"), "CanvasText");
  const background = fallback(read("--canvas-bg", "--bg"), "Canvas");
  const blockFill = fallback(read("--canvas-block", "--surface"), "Canvas");
  const blockStroke = fallback(read("--canvas-stroke", "--border"), "GrayText");
  const wire = fallback(read("--canvas-wire", "--text"), text);
  const kind = {} as Palette["kind"];
  for (const value of KINDS) {
    kind[value] = {
      fill: fallback(read(`--kind-${value}-bg`, "--canvas-block", "--surface-alt"), blockFill),
      stroke: fallback(read(`--kind-${value}-fg`, "--canvas-stroke", "--border"), blockStroke),
    };
  }
  return {
    background,
    panel: fallback(read("--surface"), background),
    grid: fallback(read("--canvas-grid", "--border"), "GrayText"),
    gridMajor: fallback(read("--canvas-grid-major", "--border"), "GrayText"),
    blockFill,
    blockStroke,
    titleFill: fallback(read("--canvas-title", "--surface-alt"), "ButtonFace"),
    text,
    textMuted: fallback(read("--text-muted"), "GrayText"),
    wire,
    wireClock: fallback(read("--canvas-clock"), wire),
    wireReset: fallback(read("--canvas-reset"), wire),
    bus: fallback(read("--canvas-bus"), wire),
    accent: fallback(read("--accent"), "Highlight"),
    selection: fallback(read("--canvas-selection", "--accent"), "Highlight"),
    error: fallback(read("--bad-fg"), text),
    warning: fallback(read("--warn-fg"), text),
    kind,
    fontUi: fallback(style?.fontFamily ?? "", "system-ui, sans-serif"),
    fontMono: fallback(read("--mono"), "monospace"),
  };
}

/** 主题切换后比较指纹，避免无意义重绘。 */
export function paletteSignature(palette: Palette): string {
  const kinds = KINDS.map((kind) => `${palette.kind[kind].fill}/${palette.kind[kind].stroke}`).join(",");
  return [
    palette.background,
    palette.panel,
    palette.grid,
    palette.gridMajor,
    palette.blockFill,
    palette.blockStroke,
    palette.titleFill,
    palette.text,
    palette.textMuted,
    palette.wire,
    palette.wireClock,
    palette.wireReset,
    palette.bus,
    palette.accent,
    palette.selection,
    palette.error,
    palette.warning,
    palette.fontUi,
    palette.fontMono,
    kinds,
  ].join("|");
}
