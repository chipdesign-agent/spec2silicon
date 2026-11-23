import { describe, expect, it } from "vitest";
import { newBlock } from "../doc";
import { CANVAS_METRICS } from "./metrics";
import {
  findClockPort,
  gateFor,
  inferGate,
  kindBadge,
  portLabel,
  symbolFor,
  type SymbolDef,
} from "./symbols";
import type { CanvasBlock } from "../types";

function block(kind: CanvasBlock["kind"], name: string, gate?: CanvasBlock["gate"]): CanvasBlock {
  const base = newBlock(kind, name, { x: 0, y: 0 });
  return gate === undefined ? base : { ...base, gate };
}

function outlineLength(def: SymbolDef): number {
  return def.outline.length + def.outlineExtra.length;
}

describe("inferGate", () => {
  it("识别独立门名与带序号/后缀的写法", () => {
    expect(inferGate("and2")).toBe("and");
    expect(inferGate("nand2")).toBe("nand");
    expect(inferGate("xor_gate")).toBe("xor");
    expect(inferGate("u_or_gate")).toBe("or");
    expect(inferGate("not")).toBe("not");
  });

  it("不把普通逻辑块名误判成门", () => {
    expect(inferGate("full_logic")).toBeNull();
    expect(inferGate("empty_logic")).toBeNull();
    expect(inferGate("order")).toBeNull();
    expect(inferGate("counter")).toBeNull();
  });
});

describe("gateFor", () => {
  it("显式 gate 只对 logic 块生效", () => {
    expect(gateFor(block("logic", "g", "nor"))).toBe("nor");
    expect(gateFor(block("logic", "and2"))).toBe("and");
    expect(gateFor(block("register", "acc", "and"))).toBeNull();
    expect(gateFor(block("mux", "and", "xor"))).toBeNull();
  });
});

describe("portLabel", () => {
  it("使用 name[msb:lsb]，单 bit 不加后缀", () => {
    expect(portLabel({ name: "clk", width: 1 })).toBe("clk");
    expect(portLabel({ name: "din", width: 8 })).toBe("din[7:0]");
    expect(portLabel({ name: "addr", width: 4 })).toBe("addr[3:0]");
  });
});

describe("symbolFor — 卡片", () => {
  it("卡片风格没有引脚、没有门外形、有标题栏", () => {
    const def = symbolFor(block("fifo", "fifo"), "card");
    expect(def.shape).toBe("box");
    expect(def.pinLength).toBe(0);
    expect(def.titleHeight).toBe(CANVAS_METRICS.titleHeight);
    expect(outlineLength(def)).toBe(0);
    expect(def.body).toEqual({ x: 0, y: 0, width: CANVAS_METRICS.blockWidth, height: def.slot.height });
  });
});

describe("symbolFor — 原理图", () => {
  it("寄存器是方框，端口名在框内，时钟三角指向 clk", () => {
    const def = symbolFor(block("register", "acc"), "schematic");
    expect(def.shape).toBe("box");
    expect(def.portInside).toBe(true);
    expect(def.body.x).toBe(CANVAS_METRICS.pinLength);
    expect(def.body.width).toBe(CANVAS_METRICS.blockWidth - CANVAS_METRICS.pinLength * 2);
    expect(def.clockPort).not.toBeNull();
    expect(outlineLength(def)).toBe(0);
  });

  it("AND/NAND/NOT/OR/XOR 使用标准轮廓，取反门带气泡", () => {
    const and = symbolFor(block("logic", "g", "and"), "schematic");
    expect(and.shape).toBe("gate");
    expect(and.gate).toBe("and");
    expect(and.outline.length).toBeGreaterThan(0);
    expect(and.bubble).toBeNull();

    const nand = symbolFor(block("logic", "g", "nand"), "schematic");
    expect(nand.bubble).not.toBeNull();

    const not = symbolFor(block("logic", "g", "not"), "schematic");
    expect(not.bubble).not.toBeNull();
    expect(not.outline.some((command) => command.kind === "arc")).toBe(false);

    const or = symbolFor(block("logic", "g", "or"), "schematic");
    expect(or.outlineExtra).toHaveLength(0);

    const xor = symbolFor(block("logic", "g", "xor"), "schematic");
    expect(xor.outlineExtra.length).toBeGreaterThan(0);
  });

  it("逻辑块没有门名时仍是方框", () => {
    const def = symbolFor(block("logic", "full_logic"), "schematic");
    expect(def.shape).toBe("box");
    expect(def.portInside).toBe(true);
  });

  it("Mux 使用梯形轮廓且端口名在框内", () => {
    const def = symbolFor(block("mux", "mux"), "schematic");
    expect(def.shape).toBe("mux");
    expect(def.portInside).toBe(true);
    expect(outlineLength(def)).toBeGreaterThan(0);
  });

  it("门主体居中，引脚长度等于主体到槽位边缘的距离", () => {
    const def = symbolFor(block("logic", "and2", "and"), "schematic");
    const expectedX = (CANVAS_METRICS.blockWidth - def.body.width) / 2;
    expect(def.body.x).toBeCloseTo(expectedX, 5);
    expect(def.pinLength).toBeCloseTo(def.body.x, 5);
  });

  it("io 块记录方向，功能块记录时钟端口", () => {
    const io = symbolFor(newBlock("io", "din", { x: 0, y: 0 }, { ioDirection: "input" }), "schematic");
    expect(io.io).toBe("input");
    const fifo = symbolFor(block("fifo", "fifo"), "schematic");
    expect(fifo.clockPort).toBe(findClockPort(block("fifo", "fifo")));
  });
});

describe("findClockPort", () => {
  it("识别 clk / clock / wr_clk，忽略数据端口", () => {
    const register = block("register", "acc");
    const clock = findClockPort(register);
    expect(clock).not.toBeNull();
    const port = register.ports.find((candidate) => candidate.id === clock);
    expect(port?.name).toBe("clk");
    expect(findClockPort(block("logic", "g"))).toBeNull();
  });
});

describe("kindBadge", () => {
  it("图标是短文本，不是 emoji", () => {
    for (const kind of ["io", "register", "counter", "mux", "alu", "logic", "fifo", "memory"] as const) {
      const badge = kindBadge(kind);
      expect(badge.length).toBeGreaterThan(0);
      expect(badge.length).toBeLessThanOrEqual(4);
      expect(badge).toMatch(/^[A-Za-z&]+$/);
    }
  });
});
