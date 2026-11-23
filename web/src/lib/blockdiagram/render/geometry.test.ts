import { describe, expect, it } from "vitest";
import { emptyDoc, newBlock } from "../doc";
import { addBlockOps, applyOps, connectOps } from "../ops";
import { CANVAS_METRICS } from "./metrics";
import {
  distanceToWire,
  netPorts,
  portAnchor,
  slotRect,
  wireDirection,
  wireEnds,
  wireMidpoint,
  wirePointAt,
  wirePoints,
  wireShape,
} from "./geometry";
import type { CanvasBlock, CanvasDoc } from "../types";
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
