import { describe, expect, it } from "vitest";
import { emptyDoc, newBlock } from "../doc";
import { addBlockOps, applyOps, connectOps } from "../ops";
import { CANVAS_METRICS } from "./metrics";
import {
  channelOffsets,
  distanceToWire,
  netPorts,
  netTitle,
  portAnchor,
  slotRect,
  wireDirection,
  wireEnds,
  wireLength,
  wireMidpoint,
  wirePointAt,
  wirePoints,
  wireShape,
} from "./geometry";
import type { CanvasBlock, CanvasDoc, CanvasNet } from "../types";
import type { ModuleKind } from "../../rtlDesign";

function place(kind: ModuleKind, name: string, x: number, y: number): CanvasBlock {
  return newBlock(kind, name, { x, y });
}

function twoBlocks(): { doc: CanvasDoc; from: CanvasBlock; to: CanvasBlock } {
  let doc = emptyDoc("geometry");
  const addFrom = addBlockOps(doc, null, "logic", { x: 0, y: 0 }, { name: "src" });
  doc = applyOps(doc, addFrom.ops);
  const addTo = addBlockOps(doc, null, "logic", { x: 400, y: 0 }, { name: "dst" });
  doc = applyOps(doc, addTo.ops);
  const fromBlock = addFrom.block;
  const toBlock = addTo.block;
  if (fromBlock === null || toBlock === null) {
    throw new Error("blocks missing");
  }
  const outPort = fromBlock.ports.find((port) => port.name === "y");
  const inPort = toBlock.ports.find((port) => port.name === "a");
  const result = connectOps(
    doc,
    null,
    { block: fromBlock.id, port: outPort?.id ?? "" },
    { block: toBlock.id, port: inPort?.id ?? "" },
  );
  expect(result.error).toBeNull();
  doc = applyOps(doc, result.ops);
  const nextFrom = doc.blocks[fromBlock.id];
  const nextTo = doc.blocks[toBlock.id];
  if (nextFrom === undefined || nextTo === undefined) {
    throw new Error("blocks missing");
  }
  return { doc, from: nextFrom, to: nextTo };
}

describe("slotRect / portAnchor", () => {
  it("卡片风格的锚点就在块边缘", () => {
    const register = place("register", "acc", 100, 100);
    const data = register.ports.find((port) => port.name === "d");
    const anchor = portAnchor(register, data?.id ?? "", "card");
    expect(anchor).toEqual({ edge: { x: 100, y: 142 }, pin: { x: 100, y: 142 } });
  });

  it("原理图风格的引脚从主体边缘伸到槽位边缘", () => {
    const register = place("register", "acc", 100, 100);
    const data = register.ports.find((port) => port.name === "d");
    const input = portAnchor(register, data?.id ?? "", "schematic");
    expect(input).toEqual({
      edge: { x: 100 + CANVAS_METRICS.pinLength, y: 142 },
      pin: { x: 100, y: 142 },
    });
    const output = register.ports.find((port) => port.name === "q");
    const anchor = portAnchor(register, output?.id ?? "", "schematic");
    expect(anchor?.pin.x).toBe(100 + CANVAS_METRICS.blockWidth);
    expect(anchor?.edge.x).toBe(100 + CANVAS_METRICS.blockWidth - CANVAS_METRICS.pinLength);
    expect(anchor?.pin.y).toBe(202);
  });

  it("未知端口或空端口返回 null", () => {
    const register = place("register", "acc", 0, 0);
    expect(portAnchor(register, "nope", "card")).toBeNull();
  });

  it("槽位矩形与模型一致：190 宽、动态高", () => {
    const register = place("register", "acc", 30, 40);
    const slot = slotRect(register);
    expect(slot.x).toBe(30);
    expect(slot.y).toBe(40);
    expect(slot.width).toBe(CANVAS_METRICS.blockWidth);
    expect(slot.height).toBe(128);
  });
});

describe("wireShape", () => {
  it("卡片风格是贝塞尔，控制点与 spatial.netGeometry 一致", () => {
    const { doc, from, to } = twoBlocks();
    const net = doc.nets[doc.net_order[0] ?? ""];
    if (net === undefined) {
      throw new Error("net missing");
    }
    const shape = wireShape(doc, net, "card");
    expect(shape?.kind).toBe("bezier");
    if (shape?.kind !== "bezier") {
      return;
    }
    expect(shape.from).toEqual({ x: 190, y: 82 });
    expect(shape.to).toEqual({ x: 400, y: 42 });
    const bend = Math.max(30, Math.abs(shape.to.x - shape.from.x) / 2);
    expect(shape.c1).toEqual({ x: 190 + bend, y: 82 });
    expect(shape.c2).toEqual({ x: 400 - bend, y: 42 });
    expect(from.ports.length).toBeGreaterThan(0);
    expect(to.ports.length).toBeGreaterThan(0);
  });

  it("原理图风格是正交折线，端点落在引脚外端", () => {
    const { doc } = twoBlocks();
    const net = doc.nets[doc.net_order[0] ?? ""];
    if (net === undefined) {
      throw new Error("net missing");
    }
    const shape = wireShape(doc, net, "schematic");
    expect(shape?.kind).toBe("polyline");
    if (shape?.kind !== "polyline") {
      return;
    }
    expect(shape.points[0]).toEqual({ x: 190, y: 82 });
    expect(shape.points[shape.points.length - 1]).toEqual({ x: 400, y: 42 });
    expect(shape.points).toHaveLength(4);
    for (const point of shape.points) {
      expect(Number.isFinite(point.x)).toBe(true);
      expect(Number.isFinite(point.y)).toBe(true);
    }
  });

  it("wireEnds 只取两端引脚，供极小缩放的直线回退使用", () => {
    const { doc } = twoBlocks();
    const net = doc.nets[doc.net_order[0] ?? ""];
    if (net === undefined) {
      throw new Error("net missing");
    }
    // 引脚外端与风格无关：两种风格都落在槽位边缘。
    expect(wireEnds(doc, net)).toEqual({
      from: { x: 190, y: 82 },
      to: { x: 400, y: 42 },
    });
  });

  it("netPorts 返回两端端口，供位宽与时钟判断使用", () => {
    const { doc } = twoBlocks();
    const net = doc.nets[doc.net_order[0] ?? ""];
    if (net === undefined) {
      throw new Error("net missing");
    }
    const ports = netPorts(doc, net);
    expect(ports?.from.name).toBe("y");
    expect(ports?.to.name).toBe("a");
    expect(ports?.from.width).toBe(8);
  });
});

describe("channelOffsets", () => {
  function netOf(doc: CanvasDoc, id: string): CanvasNet {
    const net = doc.nets[id];
    if (net === undefined) {
      throw new Error(`net missing: ${id}`);
    }
    return net;
  }

  /** src(0,0) 两个输出；dst(400,0) 两个输入；far(400,40) 一个输入。 */
  function routed(): CanvasDoc {
    const src: CanvasBlock = {
      id: "src",
      parent_id: null,
      name: "src",
      kind: "register",
      x: 0,
      y: 0,
      width: 1,
      ports: [
        { id: "q0", name: "q0", direction: "output", width: 1 },
        { id: "q1", name: "q1", direction: "output", width: 1 },
      ],
      collapsed: false,
    };
    const dst: CanvasBlock = {
      id: "dst",
      parent_id: null,
      name: "dst",
      kind: "logic",
      x: 400,
      y: 0,
      width: 1,
      ports: [
        { id: "d0", name: "d0", direction: "input", width: 1 },
        { id: "d1", name: "d1", direction: "input", width: 1 },
      ],
      collapsed: false,
    };
    const far: CanvasBlock = { ...dst, id: "far", name: "far", x: 700, y: 40, ports: [{ id: "e0", name: "e0", direction: "input", width: 1 }] };
    return {
      schema: 2,
      design: "channels",
      blocks: { src, dst, far },
      nets: {
        n1: { id: "n1", scope_id: null, from: { block: "src", port: "q0" }, to: { block: "dst", port: "d1" } },
        n2: { id: "n2", scope_id: null, from: { block: "src", port: "q1" }, to: { block: "dst", port: "d0" } },
        n3: { id: "n3", scope_id: null, from: { block: "src", port: "q0" }, to: { block: "far", port: "e0" } },
      },
      block_order: ["src", "dst", "far"],
      net_order: ["n1", "n2", "n3"],
      cursor: { block: 3, net: 3 },
    };
  }

  it("同一 midX 的多条线按 net_order 居中错到不同通道", () => {
    const doc = routed();
    const offsets = channelOffsets(doc, "schematic");
    expect(offsets.get("n1")).toBe(-CANVAS_METRICS.channelStep / 2);
    expect(offsets.get("n2")).toBe(CANVAS_METRICS.channelStep / 2);
    // 目标块不同、midX 落桶不同的单线不分配通道。
    expect(offsets.has("n3")).toBe(false);
  });

  it("card 风格不走正交路由，不分配通道", () => {
    expect(channelOffsets(routed(), "card").size).toBe(0);
  });

  it("wireShape 的 offset 只平移竖直段", () => {
    const doc = routed();
    const base = wireShape(doc, netOf(doc, "n1"), "schematic");
    const shifted = wireShape(doc, netOf(doc, "n1"), "schematic", CANVAS_METRICS, { offset: 14 });
    if (base === null || base.kind !== "polyline" || shifted === null || shifted.kind !== "polyline") {
      throw new Error("expected polyline");
    }
    expect(base.points).toHaveLength(4);
    expect(shifted.points[1]?.x).toBeCloseTo((base.points[1]?.x ?? 0) + 14, 5);
    expect(shifted.points[2]?.x).toBeCloseTo((base.points[2]?.x ?? 0) + 14, 5);
    expect(shifted.points[0]).toEqual(base.points[0]);
    expect(shifted.points[3]).toEqual(base.points[3]);
  });

  it("wireLength 累加所有段长", () => {
    expect(wireLength({ kind: "polyline", points: [{ x: 0, y: 0 }, { x: 100, y: 0 }, { x: 100, y: 50 }] })).toBe(150);
  });
});

describe("netTitle", () => {
  it("位宽取两端较大值，网名取源端口", () => {
    const { doc } = twoBlocks();
    const net = doc.nets[doc.net_order[0] ?? ""];
    if (net === undefined) {
      throw new Error("net missing");
    }
    expect(netTitle(doc, net)).toBe("y · 8-bit");
  });

  it("总线报出位宽，悬停时能直接看到 din · 8-bit", () => {
    let doc = emptyDoc("title-bus");
    const source = addBlockOps(doc, null, "io", { x: 0, y: 0 }, { name: "din", ioDirection: "input", width: 8 });
    doc = applyOps(doc, source.ops);
    const sink = addBlockOps(doc, null, "io", { x: 400, y: 0 }, { name: "dout", ioDirection: "output", width: 8 });
    doc = applyOps(doc, sink.ops);
    if (source.block === null || sink.block === null) {
      throw new Error("blocks missing");
    }
    const outPort = source.block.ports.find((port) => port.name === "din");
    const inPort = sink.block.ports.find((port) => port.name === "dout");
    const link = connectOps(
      doc,
      null,
      { block: source.block.id, port: outPort?.id ?? "" },
      { block: sink.block.id, port: inPort?.id ?? "" },
    );
    expect(link.error).toBeNull();
    doc = applyOps(doc, link.ops);
    const net = doc.nets[doc.net_order[0] ?? ""];
    if (net === undefined) {
      throw new Error("net missing");
    }
    expect(netTitle(doc, net)).toBe("din · 8-bit");
  });
});

describe("wire 几何工具", () => {
  it("贝塞尔采样点数固定且首尾吻合", () => {
    const { doc } = twoBlocks();
    const net = doc.nets[doc.net_order[0] ?? ""];
    if (net === undefined) {
      throw new Error("net missing");
    }
    const shape = wireShape(doc, net, "card");
    if (shape === null) {
      throw new Error("shape missing");
    }
    const points = wirePoints(shape);
    expect(points).toHaveLength(21);
    expect(points[0]).toEqual(shape.kind === "bezier" ? shape.from : shape.points[0]);
  });

  it("折线中点在竖直段上，方向为竖直", () => {
    const shape = {
      kind: "polyline" as const,
      points: [
        { x: 0, y: 0 },
        { x: 100, y: 0 },
        { x: 100, y: 100 },
        { x: 200, y: 100 },
      ],
    };
    const middle = wireMidpoint(shape);
    expect(middle).toEqual({ x: 100, y: 50 });
    const direction = wireDirection(shape, middle);
    expect(direction.x).toBe(0);
    expect(direction.y).toBeGreaterThan(0);
  });

  it("wirePointAt 取首尾与中点，中点与 wireMidpoint 一致", () => {
    const shape = {
      kind: "polyline" as const,
      points: [
        { x: 0, y: 0 },
        { x: 100, y: 0 },
        { x: 100, y: 100 },
        { x: 200, y: 100 },
      ],
    };
    expect(wirePointAt(shape, 0)).toEqual({ x: 0, y: 0 });
    expect(wirePointAt(shape, 1)).toEqual({ x: 200, y: 100 });
    expect(wirePointAt(shape, 0.5)).toEqual(wireMidpoint(shape));
  });

  it("wirePointAt 对贝塞尔按采样折线取点，参数越界被夹紧", () => {
    const shape = {
      kind: "bezier" as const,
      from: { x: 0, y: 0 },
      c1: { x: 30, y: 0 },
      c2: { x: 70, y: 100 },
      to: { x: 100, y: 100 },
    };
    expect(wirePointAt(shape, -1)).toEqual({ x: 0, y: 0 });
    expect(wirePointAt(shape, 2)).toEqual(shape.to);
    const middle = wirePointAt(shape, 0.5);
    expect(Number.isFinite(middle.x)).toBe(true);
    expect(Number.isFinite(middle.y)).toBe(true);
    // 贝塞尔取的是采样折线的弧长中点，与按 t=0.5 的点不必完全重合，但必须落在线上。
    expect(distanceToWire(shape, middle)).toBeLessThan(1);
    expect(middle.x).toBeGreaterThan(0);
    expect(middle.x).toBeLessThan(100);
  });

  it("距离函数在线上为 0，离线按垂距", () => {
    const { doc } = twoBlocks();
    const net = doc.nets[doc.net_order[0] ?? ""];
    if (net === undefined) {
      throw new Error("net missing");
    }
    const shape = wireShape(doc, net, "schematic");
    if (shape === null || shape.kind !== "polyline") {
      throw new Error("shape missing");
    }
    const middle = wireMidpoint(shape);
    expect(distanceToWire(shape, middle)).toBeCloseTo(0, 5);
    expect(distanceToWire(shape, { x: middle.x + 20, y: middle.y })).toBeCloseTo(20, 5);
  });
});
