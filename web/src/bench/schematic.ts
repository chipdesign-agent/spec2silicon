/**
 * 原理图风格预览页：FIFO 模板 → 自动布局 → Canvas 2D 原理图渲染。
 *
 * 这是一个静态渲染预览，用来验收"符号 + 正交折线 + 总线位宽 + 时钟虚线"，
 * 不连接任何运行证据，也不产生仿真 / 校验 / 形式结论。
 */
import { docFromLegacy } from "../lib/blockdiagram/doc";
import { applyOps, moveBlocksOps } from "../lib/blockdiagram/ops";
import { layeredLayout, layoutMoves } from "../lib/blockdiagram/layout";
import { buildSceneIndex } from "../lib/blockdiagram/spatial";
import type { CanvasDoc, Rect } from "../lib/blockdiagram/types";
import { blocksBounds, fitTo } from "../lib/blockdiagram/viewport";
import { Canvas2DRenderer } from "../lib/blockdiagram/render/canvas2d";
import { readPalette } from "../lib/blockdiagram/render/palette";
import { emptyHover } from "../lib/blockdiagram/render/types";
import type { SymbolStyle } from "../lib/blockdiagram/render/types";
import { fifoStarterDesign } from "../lib/rtlDesign";

const WIDTH = 1500;
const HEIGHT = 820;

function styleParam(): SymbolStyle {
  return new URLSearchParams(window.location.search).get("style") === "card" ? "card" : "schematic";
}

function layoutFifo(): CanvasDoc {
  const base = docFromLegacy(fifoStarterDesign());
  const plan = layeredLayout(base, null, { columnGap: 130, rowGap: 64, origin: { x: 60, y: 60 } });
  return applyOps(base, moveBlocksOps(base, layoutMoves(plan)));
}

function render(doc: CanvasDoc, style: SymbolStyle): void {
  const canvas = document.querySelector<HTMLCanvasElement>("#schematic");
  const caption = document.querySelector<HTMLElement>("#caption");
  if (canvas === null) {
    throw new Error("#schematic canvas missing");
  }
  const renderer = new Canvas2DRenderer(canvas);
  const dpr = window.devicePixelRatio || 1;
  renderer.setSize(WIDTH, HEIGHT, dpr);
  const content: Rect = blocksBounds(doc, null);
  const viewport = fitTo(content, { width: WIDTH, height: HEIGHT }, 72);
  renderer.setScene({
    doc,
    scopeId: null,
    index: buildSceneIndex(doc, null),
    viewport,
    selection: { blocks: [], net: null },
    hover: emptyHover(),
    issues: [],
    style,
    palette: readPalette(canvas),
    showGrid: true,
    showNetNames: true,
  });
  renderer.flush();
  if (caption !== null) {
    caption.textContent = `FIFO starter template · ${Object.keys(doc.blocks).length} blocks / `
      + `${Object.keys(doc.nets).length} nets · style=${style} · automatic layered layout`;
  }
  document.body.dataset["ready"] = "true";
}

render(layoutFifo(), styleParam());
