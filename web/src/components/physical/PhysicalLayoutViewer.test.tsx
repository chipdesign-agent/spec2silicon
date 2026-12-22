/**
 * PhysicalLayoutViewer 的关键流程测试（钉接线，不钉像素）。
 *
 * 1. 拿不到 WebGL 上下文时：不渲染 canvas，明说「3D 不可用」，工具条禁用；
 * 2. 有上下文时：几何只随 design/显示参数上传，纯动视角（预设按钮）不重传静态缓冲区；
 * 3. 交互映射：左键拖=平移、右键拖=轨道、滚轮=缩放、单击=拾取、拖动超阈值不算拾取；
 * 4. 统计只在画面数字变化时上报一次，相机读数写进 DOM 而不是 React state；
 * 5. 卸载要释放显存缓冲区。
 * 画面正确性只能在浏览器里复验，这里不假装能读出像素。
 */
import { act, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { I18nProvider } from "../../i18n/I18nContext";
import { LayerRegistry } from "../../lib/physical/layers";
import { parseDef } from "../../lib/physical/def";
import { bboxOfPoints, emptyDesign, summarizeLayers, type PhysicalDesign, type PhysicalShape } from "../../lib/physical/model";
import { DEFAULT_PHYSICAL_VIEWER_STATE, type PhysicalPick, type PhysicalViewerState, type PhysicalViewerStats } from "../../lib/physical/physicalViewer";
import { createFakeGL } from "../../test/webglStub";
import type { FakeGL } from "../../test/webglStub";
import { SAMPLE_DEF } from "../../test/layoutFixture";
import type { GL } from "../../lib/gl/core";
import { PhysicalLayoutViewer } from "./PhysicalLayoutViewer";

const registry = new LayerRegistry();

/** 由用例置位的假 WebGL 上下文：null 表示「浏览器给不出 3D 上下文」。 */
let activeGL: GL | null = null;
let fake: FakeGL | null = null;
const baseGetContext = HTMLCanvasElement.prototype.getContext;
/** 手动驱动的帧队列：不依赖 jsdom 的 rAF 时序，也不让每帧回调跑到 act 外面。 */
let queue: FrameRequestCallback[] = [];
let seq = 0;

function installContextStub(): void {
  Object.defineProperty(HTMLCanvasElement.prototype, "getContext", {
    configurable: true,
    value: function (this: HTMLCanvasElement, kind: string): unknown {
      if ((kind === "webgl2" || kind === "webgl") && activeGL !== null && fake !== null) {
        // 真上下文的 canvas 指回宿主元素，resize() 才写得进尺寸。
        (fake.gl as unknown as { canvas: HTMLCanvasElement }).canvas = this;
        return activeGL;
      }
      return baseGetContext.call(this, kind as "2d");
    } as unknown as typeof HTMLCanvasElement.prototype.getContext,
  });
}

/** 跑掉当前排队的所有帧（含构建与绘制）。 */
function pump(): number {
  const callbacks = queue.splice(0, queue.length);
  act(() => {
    for (const callback of callbacks) {
      callback(Date.now());
    }
  });
  return callbacks.length;
}

function staticUploads(): number {
  if (fake === null) return 0;
  return fake.calls.filter((call) => call.name === "bufferData" && call.args[2] === fake!.gl.STATIC_DRAW).length;
}

function drawCalls(): number {
  if (fake === null) return 0;
  return fake.calls.filter((call) => call.name === "drawElements" || call.name === "drawArrays").length;
}

function readout(): string {
  const canvas = screen.queryByLabelText("3D physical layout");
  const wrap = canvas?.parentElement ?? document.body;
  return wrap.textContent ?? "";
}

type HarnessProps = {
  design: Parameters<typeof PhysicalLayoutViewer>[0]["design"];
  onPick?: (pick: PhysicalPick | null) => void;
  onPickStack?: (picks: PhysicalPick[]) => void;
  onStats?: (stats: PhysicalViewerStats) => void;
  onViewportChange?: (viewport: PhysicalViewerStats["viewport"], zoom: number) => void;
  loading?: boolean;
};

function Harness({ design, onPick, onPickStack, onStats, onViewportChange, loading }: HarnessProps) {
  const [state, setState] = useState<PhysicalViewerState>(DEFAULT_PHYSICAL_VIEWER_STATE);
  return (
    <I18nProvider initialLang="en">
      <PhysicalLayoutViewer
        design={design}
        state={state}
        registry={registry}
        loading={loading}
        onStateChange={(patch) => setState((prev) => ({ ...prev, ...patch }))}
        onPick={onPick}
        onPickStack={onPickStack}
        onStats={onStats}
        onViewportChange={onViewportChange}
      />
    </I18nProvider>
  );
}

const design = parseDef(SAMPLE_DEF, { registry });

/**
 * 拾取用例用手工设计：SAMPLE_DEF 里的铜皮是几条细走线，在缩放后的视口里只占几个像素，
 * 射到哪个像素全靠运气。这里铺一块覆盖整个 die 的 Metal2，命中与不命中才有确定位置。
 */
function plateDesign(): PhysicalDesign {
  const built = emptyDesign("def", "plate");
  built.die = { minX: 0, minY: 0, maxX: 20000, maxY: 20000 };
  const rect = (minX: number, minY: number, maxX: number, maxY: number) => [
    { x: minX, y: minY },
    { x: maxX, y: minY },
    { x: maxX, y: maxY },
    { x: minX, y: maxY },
  ];
  type ShapeInit = Omit<PhysicalShape, "id" | "bbox" | "width" | "widthSource"> &
    Partial<Pick<PhysicalShape, "width" | "widthSource">>;
  const mk = (id: string, init: ShapeInit): PhysicalShape => ({
    width: 0,
    widthSource: "explicit",
    ...init,
    id,
    bbox: bboxOfPoints(init.points) ?? { minX: 0, minY: 0, maxX: 0, maxY: 0 },
  });
  built.shapes.push(
    mk("plate", { layer: "Metal2", role: "wire", kind: "polygon", net: "clk", points: rect(0, 0, 20000, 20000) }),
  );
  built.layers = summarizeLayers(built);
  return built;
}

beforeEach(() => {
  activeGL = null;
  fake = null;
  queue = [];
  seq = 0;
  installContextStub();
  // 接管排帧：不抢时序也能确定“这一帧到底有没有跑”，没跑就不算画过。
  vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => {
    queue.push(callback);
    seq += 1;
    return seq;
  });
  vi.stubGlobal("cancelAnimationFrame", () => undefined);
  // jsdom 不做布局：canvas 的 clientWidth/clientHeight 恒为 0，渲染器会退回默认的 300×150，
  // 与下面给定的 800×600 矩形对不上，拾取射线就会落到完全不同的像素上。
  Object.defineProperty(HTMLCanvasElement.prototype, "clientWidth", { configurable: true, get: () => 800 });
  Object.defineProperty(HTMLCanvasElement.prototype, "clientHeight", { configurable: true, get: () => 600 });
  // jsdom 的矩形恒为 0：给一个真实的视口尺寸与左上角偏移，拾取坐标才经得起核对。
  vi.spyOn(Element.prototype, "getBoundingClientRect").mockReturnValue({
    width: 800, height: 600, left: 120, top: 60, right: 920, bottom: 660, x: 120, y: 60,
    toJSON: () => ({}),
  } as unknown as DOMRect);
});

afterEach(() => {
  Object.defineProperty(HTMLCanvasElement.prototype, "getContext", {
    configurable: true,
    value: baseGetContext,
  });
  activeGL = null;
  fake = null;
  vi.useRealTimers();
});

describe("PhysicalLayoutViewer — 上下文可用性", () => {
  it("给不出 WebGL 时不渲染画布，也不画占位版图", () => {
    render(<Harness design={design} />);

    expect(screen.getByText(/3D is unavailable/)).toBeTruthy();
    expect(screen.queryByLabelText("3D physical layout")).toBeNull();
    expect((screen.getByRole("button", { name: "Iso" }) as HTMLButtonElement).disabled).toBe(true);
    // 没有画布就没有假象：既不报已渲染，也不列出任何相机读数。
    expect(fake).toBeNull();
  });

  it("上下文可用时构建几何并上报真实统计", () => {
    fake = createFakeGL();
    activeGL = fake.gl;
    const onStats = vi.fn();
    render(<Harness design={design} onStats={onStats} />);

    expect(screen.getByLabelText("3D physical layout")).toBeTruthy();
    expect(pump()).toBeGreaterThan(0);

    const stats = onStats.mock.calls[onStats.mock.calls.length - 1]?.[0] as PhysicalViewerStats;
    expect(stats.status).toBe("ok");
    expect(stats.built).toBe(true);
    expect(stats.scene?.drawn).toBeGreaterThan(0);
    expect(staticUploads()).toBeGreaterThan(0);
    expect(drawCalls()).toBeGreaterThan(0);
    expect(readout()).toContain("dbu");
  });

  it("统计只在画面数字变化时上报，纯动相机不重复推送", () => {
    fake = createFakeGL();
    activeGL = fake.gl;
    const onStats = vi.fn();
    render(<Harness design={design} onStats={onStats} />);
    pump();
    const afterBuild = onStats.mock.calls.length;

    // 平移/缩放只动相机：statsKey 不含相机，所以不应再拽父组件重渲染。
    fireEvent.pointerDown(screen.getByLabelText("3D physical layout"), { pointerId: 1, button: 0, clientX: 400, clientY: 300 });
    fireEvent.pointerMove(screen.getByLabelText("3D physical layout"), { pointerId: 1, clientX: 460, clientY: 330 });
    fireEvent.pointerUp(screen.getByLabelText("3D physical layout"), { pointerId: 1, clientX: 460, clientY: 330 });
    pump();
    expect(onStats.mock.calls.length).toBe(afterBuild);
  });

  it("reports a settled viewport only when its bounds or zoom change", async () => {
    fake = createFakeGL();
    activeGL = fake.gl;
    const onViewportChange = vi.fn();
    const view = render(<Harness design={design} onViewportChange={onViewportChange} />);
    pump();
    await new Promise((resolve) => setTimeout(resolve, 200));
    expect(onViewportChange).toHaveBeenCalledTimes(1);

    view.rerender(<Harness design={{ ...design }} onViewportChange={onViewportChange} />);
    pump();
    await new Promise((resolve) => setTimeout(resolve, 200));
    expect(onViewportChange).toHaveBeenCalledTimes(1);
  });

  it("换视角预设不重传静态几何，但会重画一帧", () => {
    fake = createFakeGL();
    activeGL = fake.gl;
    render(<Harness design={design} />);
    pump();
    fake.reset();

    fireEvent.click(screen.getByRole("button", { name: "Front" }));
    expect(pump()).toBeGreaterThan(0);
    // 只转相机：几何必须留在显存里，不重新上传。
    expect(staticUploads()).toBe(0);
    expect(drawCalls()).toBeGreaterThan(0);
  });
});

describe("PhysicalLayoutViewer — 交互映射", () => {
  beforeEach(() => {
    fake = createFakeGL();
    activeGL = fake.gl;
  });

  it("鼠标移动更新光标处的数据库读数（减去画布在页面上的偏移）", () => {
    render(<Harness design={design} />);
    pump();
    const canvas = screen.getByLabelText("3D physical layout") as HTMLCanvasElement;
    const before = readout();

    fireEvent.pointerMove(canvas, { pointerId: 7, clientX: 120, clientY: 60 });
    // 未按下任何键：只写 DOM 读数，不产生绘制帧。
    expect(readout()).not.toBe(before);
    expect(readout()).toMatch(/↗ .* dbu/);
  });

  it("左键拖动是平移，右键拖动是轨道旋转", () => {
    render(<Harness design={design} />);
    pump();
    const canvas = screen.getByLabelText("3D physical layout") as HTMLCanvasElement;

    fireEvent.pointerDown(canvas, { pointerId: 1, button: 0, clientX: 500, clientY: 360 });
    fireEvent.pointerMove(canvas, { pointerId: 1, clientX: 540, clientY: 380 });
    fireEvent.pointerUp(canvas, { pointerId: 1, clientX: 540, clientY: 380 });
    pump();
    const panned = readout();

    fireEvent.pointerDown(canvas, { pointerId: 2, button: 2, clientX: 500, clientY: 360 });
    fireEvent.pointerMove(canvas, { pointerId: 2, clientX: 560, clientY: 420 });
    fireEvent.pointerUp(canvas, { pointerId: 2, clientX: 560, clientY: 420 });
    pump();
    expect(readout()).not.toBe(panned);
    // 轨道旋转会改变俯仰角，读数里的角度部分跟着变。
    expect(readout()).toMatch(/dbu/);
  });

  it("滚轮以光标为锚点缩放，且阻止页面滚动", () => {
    render(<Harness design={design} />);
    pump();
    const canvas = screen.getByLabelText("3D physical layout") as HTMLCanvasElement;
    const before = readout();

    const event = new Event("wheel", { bubbles: true, cancelable: true });
    Object.assign(event, { clientX: 520, clientY: 360, deltaY: -120 });
    fireEvent(canvas, event);
    expect(event.defaultPrevented).toBe(true);
    pump();
    expect(readout()).not.toBe(before);
    expect(readout()).toMatch(/×/);
  });

  it("单击拾取铜皮：命中结果交给父级，拖动超过阈值不算拾取", () => {
    const onPick = vi.fn();
    render(<Harness design={plateDesign()} onPick={onPick} />);
    pump();
    const canvas = screen.getByLabelText("3D physical layout") as HTMLCanvasElement;
    // 顶视 + 重新取景：画布正中就是 die 正中，边缘则是 fit 留白。
    fireEvent.click(screen.getByRole("button", { name: "Top" }));
    pump();

    // getBoundingClientRect 桩里画布左上角在 (120, 60)：局部坐标必须减掉这个偏移。
    fireEvent.pointerDown(canvas, { pointerId: 3, button: 0, clientX: 520, clientY: 360 });
    fireEvent.pointerUp(canvas, { pointerId: 3, clientX: 520, clientY: 360 });
    const pick = onPick.mock.calls[0]?.[0] as PhysicalPick | null;
    expect(pick?.shapeId).toBe("plate");

    // 留白区（局部 (10,10)）：那里没有铜，不能凭空报一个对象。
    onPick.mockClear();
    fireEvent.pointerDown(canvas, { pointerId: 4, button: 0, clientX: 130, clientY: 70 });
    fireEvent.pointerUp(canvas, { pointerId: 4, clientX: 130, clientY: 70 });
    expect(onPick.mock.calls[0]?.[0]).toBeNull();

    // 同一起点拖 30px：这是平移，不该顺手改掉选中项。
    onPick.mockClear();
    fireEvent.pointerDown(canvas, { pointerId: 5, button: 0, clientX: 520, clientY: 360 });
    fireEvent.pointerMove(canvas, { pointerId: 5, clientX: 550, clientY: 360 });
    fireEvent.pointerUp(canvas, { pointerId: 5, clientX: 550, clientY: 360 });
    expect(onPick).not.toHaveBeenCalled();
  });

  it("Alt+ 单击列出该像素下的叠层候选", () => {
    const onPickStack = vi.fn();
    render(<Harness design={plateDesign()} onPickStack={onPickStack} />);
    pump();
    const canvas = screen.getByLabelText("3D physical layout") as HTMLCanvasElement;
    fireEvent.click(screen.getByRole("button", { name: "Top" }));
    pump();

    fireEvent.pointerDown(canvas, { pointerId: 6, button: 0, clientX: 520, clientY: 360 });
    fireEvent.pointerUp(canvas, { pointerId: 6, clientX: 520, clientY: 360, altKey: true });
    const hits = onPickStack.mock.calls[0]?.[0] as PhysicalPick[];
    expect(Array.isArray(hits)).toBe(true);
    expect(hits.map((hit) => hit.shapeId)).toEqual(["plate"]);
  });
});

describe("PhysicalLayoutViewer — 显示参数", () => {
  beforeEach(() => {
    fake = createFakeGL();
    activeGL = fake.gl;
  });

  it("堆叠滑杆与 Auto 按父级状态来回切换", () => {
    render(<Harness design={design} />);
    pump();

    const auto = () => screen.getByRole("button", { name: "Auto" }) as HTMLButtonElement;
    // 默认 zScale=null（按 die 尺寸自适应），此时“回到自适应”无意义，必须禁用。
    expect(auto().disabled).toBe(true);
    const slider = screen.getByLabelText(/^Stack ×/) as HTMLInputElement;
    expect(slider.value).not.toBe("2.5");

    fireEvent.change(slider, { target: { value: "2.5" } });
    expect(screen.getByText("2.50×")).toBeTruthy();
    expect(auto().disabled).toBe(false);

    fireEvent.click(auto());
    expect(auto().disabled).toBe(true);
    expect(screen.queryByText("2.50×")).toBeNull();
  });

  it("布局行与引脚标注两个开关各自回传一项", () => {
    render(<Harness design={design} />);
    pump();

    fireEvent.click(screen.getByLabelText("Placement rows"));
    expect((screen.getByLabelText("Placement rows") as HTMLInputElement).checked).toBe(false);
    fireEvent.click(screen.getByLabelText("Port labels"));
    expect((screen.getByLabelText("Port labels") as HTMLInputElement).checked).toBe(false);
  });

  it("字节还在下载与「没有版图」是两句话", () => {
    const { rerender } = render(<Harness design={null} loading />);
    expect(screen.getByText("Reading the artifact body…")).toBeTruthy();
    expect(screen.queryByText("No layout body loaded.")).toBeNull();
    rerender(<Harness design={null} loading={false} />);
    expect(screen.getByText("No layout body loaded.")).toBeTruthy();
  });

  it("卸载时释放显存缓冲区", () => {
    fake = createFakeGL();
    activeGL = fake.gl;
    const view = render(<Harness design={design} />);
    pump();
    fake.reset();

    view.unmount();
    expect(fake.calls.some((call) => call.name === "deleteBuffer")).toBe(true);
  });
});
