import { describe, expect, it } from "vitest";
import { paletteSignature, readPalette } from "./palette";

function elementWith(tokens: Record<string, string>): HTMLElement {
  const element = document.createElement("div");
  const view = {
    getComputedStyle: () => ({
      getPropertyValue: (name: string) => tokens[name] ?? "",
      fontFamily: "Test Sans",
    }),
  };
  Object.defineProperty(element, "ownerDocument", {
    configurable: true,
    value: { defaultView: view },
  });
  return element;
}

function allColors(): string[] {
  const palette = readPalette();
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
    ...Object.values(palette.kind).flatMap((entry) => [entry.fill, entry.stroke]),
  ];
}

describe("readPalette", () => {
  it("令牌缺失时回退到 CSS 系统色，不出现十六进制字面量", () => {
    for (const color of allColors()) {
      expect(color.length).toBeGreaterThan(0);
      expect(color).not.toMatch(/#[0-9a-f]{3,8}/i);
    }
  });

  it("运行时读取 CSS 变量，原理图连线默认用 --canvas-wire", () => {
    const palette = readPalette(elementWith({
      "--text": "rgb(9, 9, 9)",
      "--bg": "rgb(1, 1, 1)",
      "--canvas-wire": "rgb(9, 9, 9)",
      "--canvas-clock": "rgb(2, 2, 2)",
      "--kind-fifo-bg": "rgb(4, 5, 6)",
      "--kind-fifo-fg": "rgb(7, 8, 9)",
      "--mono": "Test Mono",
    }));
    expect(palette.wire).toBe("rgb(9, 9, 9)");
    expect(palette.wireClock).toBe("rgb(2, 2, 2)");
    expect(palette.kind.fifo).toEqual({ fill: "rgb(4, 5, 6)", stroke: "rgb(7, 8, 9)" });
    expect(palette.fontUi).toBe("Test Sans");
    expect(palette.fontMono).toBe("Test Mono");
  });

  it("未单独定义的块类型回退到通用块色", () => {
    const palette = readPalette(elementWith({
      "--canvas-block": "rgb(3, 3, 3)",
      "--canvas-stroke": "rgb(4, 4, 4)",
    }));
    expect(palette.kind.alu).toEqual({ fill: "rgb(3, 3, 3)", stroke: "rgb(4, 4, 4)" });
    expect(palette.kind.memory.fill).toBe("rgb(3, 3, 3)");
  });
});

describe("paletteSignature", () => {
  it("令牌变化时指纹变化，相同令牌指纹稳定", () => {
    const a = readPalette(elementWith({ "--text": "rgb(1, 1, 1)" }));
    const b = readPalette(elementWith({ "--text": "rgb(1, 1, 1)" }));
    const c = readPalette(elementWith({ "--text": "rgb(2, 2, 2)" }));
    expect(paletteSignature(a)).toBe(paletteSignature(b));
    expect(paletteSignature(a)).not.toBe(paletteSignature(c));
  });
});
