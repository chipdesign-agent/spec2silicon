/**
 * BlockCanvas 的 2D/3D 关键流程测试。
 *
 * 这里钉的是"接线"而不是像素：
 * - 渲染器拿不到 WebGL 时必须如实退回 2D，并把 3D 按钮禁掉说明原因；
 * - 真能拿到 WebGL（假上下文桩）时进入 3D，统计写进视图条，右键拖拽变成轨道旋转；
 * - 上下文中途丢帧时退回 2D，不把画布留在空白上冒充 3D；
 * - 换维度会换掉 canvas 元素，所以交互（放置、平移）必须在新节点上继续生效。
 * 像素级正确性只能在浏览器里复验，这里不假装能读出画面。
 */
import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { placeTool, SELECT_TOOL } from "../../lib/blockdiagram/tools";
import { emptyDoc } from "../../lib/blockdiagram/doc";
import { addBlockOps, applyOps, connectOps } from "../../lib/blockdiagram/ops";
import { createFakeGL } from "../../test/webglStub";
import type { CanvasBlock, CanvasDoc } from "../../lib/blockdiagram/types";
import type { FakeGL } from "../../test/webglStub";
import type { GL } from "../../lib/gl/core";
import { BlockCanvas, type CanvasRegion } from "./BlockCanvas";
import { useBlockEditor } from "./useBlockEditor";
import type { DesignId } from "./useBlockEditor";

/** 由用例置位的假 WebGL 上下文：null 表示"浏览器给不出 3D 上下文"。 */
let activeGL: GL | null = null;
/** 置为 true 后所有 buffer 上传直接抛错，用来模拟运行途中上下文丢掉的帧。 */
let brokenUpload = false;
const baseGetContext = HTMLCanvasElement.prototype.getContext;

/** bufferData 抛错 = 上下文跑了中途：组件必须把它当成"3D 不可用"而不是静默留白。 */
function wrapGL(gl: GL): GL {
  return new Proxy(gl as unknown as object, {
    get(target, property, receiver) {
      if (property === "bufferData" && brokenUpload) {
        return () => {
          throw new Error("CONTEXT_LOST_WEBGL");
        };
      }
      return Reflect.get(target, property, receiver);
    },
  }) as unknown as GL;
}

/**
 * 覆盖 canvas.getContext：webgl 走假上下文（并把 canvas 指回真元素，size 才写得进去），
 * 2d 落回 setup.ts 的 no-op 桩，让 2D 分支照常跑。
 */
function installContextStub(): void {
  Object.defineProperty(HTMLCanvasElement.prototype, "getContext", {
    configurable: true,
    value: function (this: HTMLCanvasElement, kind: string): unknown {
      if ((kind === "webgl2" || kind === "webgl") && activeGL !== null) {
        const gl = wrapGL(activeGL);
        (gl as unknown as { canvas: HTMLCanvasElement }).canvas = this;
        return gl;
      }
      return baseGetContext.call(this, kind as "2d");
    } as unknown as typeof HTMLCanvasElement.prototype.getContext,
  });
}

function restoreContextStub(): void {
  Object.defineProperty(HTMLCanvasElement.prototype, "getContext", {
    configurable: true,
    value: baseGetContext,
  });
}

function add(
  doc: CanvasDoc,
  kind: "io" | "register" | "logic",
  name: string,
  at: { x: number; y: number },
  options: { width?: number; ioDirection?: "input" | "output" } = {},
): { doc: CanvasDoc; block: CanvasBlock } {
  const result = addBlockOps(doc, null, kind, at, {
    name,
    ...(options.width === undefined ? {} : { width: options.width }),
    ...(options.ioDirection === undefined ? {} : { ioDirection: options.ioDirection }),
  });
  expect(result.error).toBeNull();
  if (result.block === null) {
    throw new Error("block missing");
  }
  return { doc: applyOps(doc, result.ops), block: result.block };
}

/** 两块一线：3D 挤出后既有实体块也有网线，统计里能分别核对。 */
function wiredDoc(): CanvasDoc {
  const empty = emptyDoc("canvas-dimension");
  const source = add(empty, "io", "din", { x: 0, y: 0 }, { ioDirection: "input", width: 1 });
  const sink = add(source.doc, "register", "acc", { x: 400, y: 0 }, { width: 1 });
  const from = source.block.ports.find((port) => port.name === "din");
  const to = sink.block.ports.find((port) => port.name === "d");
  const linked = connectOps(sink.doc, null, { block: source.block.id, port: from?.id ?? "" }, {
    block: sink.block.id, port: to?.id ?? "",
  });
  expect(linked.error).toBeNull();
  return applyOps(sink.doc, linked.ops);
}

function Harness({ initialDoc }: { initialDoc: CanvasDoc }): JSX.Element {
  const [tool, setTool] = useState(SELECT_TOOL);
  const [region, setRegion] = useState<CanvasRegion | null>(null);
  const changes: CanvasDoc[] = [];
  const editor = useBlockEditor("fifo" as DesignId, {
    hosted: { initialDoc, onChange: (doc) => { changes.push(doc); } },
  });
  return (
    <div>
      <button type="button" onClick={() => setTool(placeTool("logic"))}>Place logic</button>
      <button type="button" onClick={() => setTool({ mode: "region" })}>Select area</button>
      <BlockCanvas editor={editor} tool={tool} onToolChange={setTool} keyboardScope="canvas"
        region={region} onRegion={setRegion} />
      {region ? <output aria-label="Region hits">{region.blocks.length} blocks · {region.nets.length} wires</output> : null}
      <p>{editor.blocks.length} blocks · {editor.nets.length} connections</p>
    </div>
  );
}

it("keeps region picks separate from edits and clears the overlay with Escape", () => {
  render(<Harness initialDoc={wiredDoc()} />);
  fireEvent.click(screen.getByRole("button", { name: "Select area" }));
  const canvas = screen.getByTestId("blocks-canvas");
  fireEvent.pointerDown(canvas, { button: 0, pointerId: 1, clientX: 1, clientY: 1 });
  fireEvent.pointerMove(canvas, { pointerId: 1, clientX: 900, clientY: 480 });
  fireEvent.pointerUp(canvas, { button: 0, pointerId: 1, clientX: 900, clientY: 480 });
  expect(screen.getByLabelText("Region hits").textContent).toBe("2 blocks · 1 wires");
  expect(screen.getByTestId("rtl-active-region")).toBeTruthy();
  fireEvent.keyDown(canvas, { key: "Escape", code: "Escape" });
  expect(screen.queryByTestId("rtl-active-region")).toBeNull();
  expect(screen.getByText("2 blocks · 1 connections")).toBeTruthy();
});

function statsText(container: HTMLElement): string {
  return container.querySelector(".blocks-viewbar-stats")?.textContent ?? "";
}

const canvas = () => screen.getByLabelText("Block diagram canvas") as HTMLCanvasElement;
const button = (name: string) => screen.queryByRole("button", { name });

beforeEach(() => {
  activeGL = null;
  brokenUpload = false;
  installContextStub();
  // jsdom 的矩形恒为 0，画布会退化成 1x1 并把内容裁光；给一个真实的视口尺寸。
  vi.spyOn(Element.prototype, "getBoundingClientRect").mockReturnValue({
    width: 800, height: 600, left: 0, top: 0, right: 800, bottom: 600, x: 0, y: 0,
    toJSON: () => ({}),
  } as unknown as DOMRect);
});

afterEach(() => {
  restoreContextStub();
  vi.restoreAllMocks();
});

describe("BlockCanvas — 维度选择与诚实降级", () => {
  it("首屏停在 2D：只有维度按钮，没有 3D 视角控件", () => {
    const { container } = render(<Harness initialDoc={wiredDoc()} />);
    expect(canvas().tagName).toBe("CANVAS");
    expect((button("2D") as HTMLButtonElement).getAttribute("aria-pressed")).toBe("true");
    expect((button("3D") as HTMLButtonElement).disabled).toBe(false);
    expect(button("Top")).toBeNull();
    expect(statsText(container)).toBe("");
    // 2D 分支跑起来后落盘的是可用维度，下次挂载不会反复去试坏掉的 3D。
    expect(localStorage.getItem("cda.canvas.dimension")).toBe("2d");
  });

  it("拿不到 WebGL 时点 3D 退回 2D，禁用 3D 按钮并写明原因", () => {
    const { container } = render(<Harness initialDoc={wiredDoc()} />);
    fireEvent.click(button("3D") as HTMLButtonElement);
    expect((button("3D") as HTMLButtonElement).disabled).toBe(true);
    expect((button("3D") as HTMLButtonElement).title).toContain("WebGL is unavailable");
    expect((button("2D") as HTMLButtonElement).getAttribute("aria-pressed")).toBe("true");
    expect(button("Top")).toBeNull();
    expect(statsText(container)).toBe("");
    expect(screen.getByText("2 blocks · 1 connections")).toBeTruthy();
    // 记录的是实际在跑的维度，而不是用户刚点的那个。
    expect(localStorage.getItem("cda.canvas.dimension")).toBe("2d");
  });

  it("3D 可用时进入挤出视图，并把真实构建统计写进视图条", () => {
    const fake: FakeGL = createFakeGL();
    activeGL = fake.gl;
    const { container } = render(<Harness initialDoc={wiredDoc()} />);
    fireEvent.click(button("3D") as HTMLButtonElement);

    expect(button("Top")).not.toBeNull();
    expect(button("Iso")).not.toBeNull();
    expect(button("Rotate the view left")).not.toBeNull();
    expect(screen.getByText(/Rotate: right-drag/)).toBeTruthy();
    expect((button("2D") as HTMLButtonElement).getAttribute("aria-pressed")).toBe("false");
    expect(localStorage.getItem("cda.canvas.dimension")).toBe("3d");

    const stats = statsText(container);
    const triangles = Number(/([\d,]+) tris/.exec(stats)?.[1]?.replace(/,/g, "") ?? "0");
    expect(triangles).toBeGreaterThan(0);
    expect(stats).toContain("2 blocks");
    expect(stats).toContain("1 nets");
    // 挤出几何必须真的上传过缓冲区，而不只是记了几笔数字。
    expect(fake.calls.some((call) => call.name === "bufferData" && call.args[2] === fake.gl.STATIC_DRAW)).toBe(true);
    expect(fake.calls.some((call) => call.name === "drawElements")).toBe(true);
  });

  it("切回 2D 后清掉 3D 统计与视角控件，并释放显存缓冲区", () => {
    const fake: FakeGL = createFakeGL();
    activeGL = fake.gl;
    const { container } = render(<Harness initialDoc={wiredDoc()} />);
    fireEvent.click(button("3D") as HTMLButtonElement);
    expect(statsText(container)).not.toBe("");
    fake.reset();
    fireEvent.click(button("2D") as HTMLButtonElement);

    expect(button("Top")).toBeNull();
    expect(statsText(container)).toBe("");
    expect(screen.getByText(/Pan: right\/middle-drag/)).toBeTruthy();
    expect(localStorage.getItem("cda.canvas.dimension")).toBe("2d");
    // dispose 必须删掉上传过的缓冲区，否则来回切维度会漏显存。
    expect(fake.countOf("deleteBuffer")).toBeGreaterThan(0);
    // 回到 2D 之后仍然画得出东西。
    expect(screen.getByText("2 blocks · 1 connections")).toBeTruthy();
  });
});

describe("BlockCanvas — 3D 交互", () => {
  it("右键拖拽是轨道旋转：顶视随之失选，点 Top 又回到逐像素等价的俯视", () => {
    activeGL = createFakeGL().gl;
    render(<Harness initialDoc={wiredDoc()} />);
    fireEvent.click(button("3D") as HTMLButtonElement);
    const top = () => button("Top") as HTMLButtonElement;
    expect(top().getAttribute("aria-pressed")).toBe("true");

    fireEvent.pointerDown(canvas(), { button: 2, pointerId: 1, clientX: 400, clientY: 300 });
    fireEvent.pointerMove(canvas(), { button: 2, pointerId: 1, clientX: 470, clientY: 240 });
    fireEvent.pointerUp(canvas(), { button: 2, pointerId: 1, clientX: 470, clientY: 240 });

    expect(top().getAttribute("aria-pressed")).toBe("false");
    // 旋转是相机动作，不改文档：块数与连线数保持原样。
    expect(screen.getByText("2 blocks · 1 connections")).toBeTruthy();

    fireEvent.click(top());
    expect(top().getAttribute("aria-pressed")).toBe("true");
    fireEvent.click(button("Iso") as HTMLButtonElement);
    expect(top().getAttribute("aria-pressed")).toBe("false");
    expect((button("Iso") as HTMLButtonElement).className).toContain("is-active");
  });

  it("斜视状态下放置块仍走地面映射，落点写进文档", () => {
    activeGL = createFakeGL().gl;
    render(<Harness initialDoc={wiredDoc()} />);
    fireEvent.click(button("3D") as HTMLButtonElement);
    fireEvent.click(button("Iso") as HTMLButtonElement);
    fireEvent.click(button("Place logic") as HTMLButtonElement);
    expect(screen.getByText(/Click the canvas to place/)).toBeTruthy();
    fireEvent.pointerDown(canvas(), { button: 0, pointerId: 1, clientX: 500, clientY: 320 });
    expect(screen.getByText("3 blocks · 1 connections")).toBeTruthy();
    // 放置后自动回到选择工具，提示随之消失。
    expect(screen.queryByText(/Click the canvas to place/)).toBeNull();
  });

  it("右键短按（不拖动）在 3D 下仍然出上下文菜单", () => {
    activeGL = createFakeGL().gl;
    render(<Harness initialDoc={wiredDoc()} />);
    fireEvent.click(button("3D") as HTMLButtonElement);
    fireEvent.pointerDown(canvas(), { button: 2, pointerId: 1, clientX: 400, clientY: 300 });
    fireEvent.pointerUp(canvas(), { button: 2, pointerId: 1, clientX: 400, clientY: 300 });
    expect(screen.getByRole("menu")).toBeTruthy();
    expect(screen.getByRole("menuitem", { name: "Ask AI about this diagram" })).toBeTruthy();
  });

  it("上传中途失败：退回 2D 继续编辑，不把画布留在空白上", () => {
    activeGL = createFakeGL().gl;
    const { container } = render(<Harness initialDoc={wiredDoc()} />);
    fireEvent.click(button("3D") as HTMLButtonElement);
    expect(statsText(container)).not.toBe("");

    // 下一次文档变更触发的重建会撞上一个已丢失的上下文。
    brokenUpload = true;
    fireEvent.click(button("Place logic") as HTMLButtonElement);
    fireEvent.pointerDown(canvas(), { button: 0, pointerId: 1, clientX: 300, clientY: 300 });

    expect((button("3D") as HTMLButtonElement).disabled).toBe(true);
    expect((button("2D") as HTMLButtonElement).getAttribute("aria-pressed")).toBe("true");
    expect(button("Top")).toBeNull();
    expect(statsText(container)).toBe("");
    // 退回 2D 之后编辑照常记账。
    expect(screen.getByText("3 blocks · 1 connections")).toBeTruthy();
  });
});
