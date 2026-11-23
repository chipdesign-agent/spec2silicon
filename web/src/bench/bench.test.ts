import { describe, expect, it } from "vitest";
import { perOpMs, round, summarize } from "./measure";
import { addDagNets, assignGates, makeScenario, parseScenario } from "./scenario";
import { emptyDoc, newBlock } from "../lib/blockdiagram/doc";
import { seededRandom } from "../lib/blockdiagram/random";
import type { CanvasDoc } from "../lib/blockdiagram/types";

describe("measure", () => {
  it("最近秩法统计：空样本为 0，单值样本各分位数相同", () => {
    expect(summarize([])).toEqual({ n: 0, avgMs: 0, p50Ms: 0, p95Ms: 0, maxMs: 0 });
    expect(summarize([7])).toEqual({ n: 1, avgMs: 7, p50Ms: 7, p95Ms: 7, maxMs: 7 });
  });

  it("p50/p95 取最近秩，不插值", () => {
    const sample = summarize([1, 2, 3, 4, 5]);
    expect(sample.avgMs).toBe(3);
    expect(sample.p50Ms).toBe(3);
    expect(sample.p95Ms).toBe(5);
    expect(sample.maxMs).toBe(5);
  });

  it("perOpMs 换算单次耗时，round 截断小数", () => {
    expect(perOpMs(4, 400)).toBe(0.01);
    expect(perOpMs(1, 0)).toBe(0);
    expect(round(1.23456, 3)).toBe(1.235);
    expect(round(Number.NaN)).toBe(0);
  });
});

describe("bench 场景", () => {
  it("块数与线数符合 1:2，所有连线都是 output → input 且无环", () => {
    const scenario = makeScenario({ blocks: 200, netsPerBlock: 2 }, 7);
    const doc = parseScenario(scenario.json, { blocks: 200, netsPerBlock: 2 });
    expect(Object.keys(doc.blocks)).toHaveLength(200);
    expect(Object.keys(doc.nets)).toHaveLength(400);
    expect(doc.block_order).toHaveLength(200);
    const order = new Map(doc.block_order.map((id, index) => [id, index]));
    for (const net of Object.values(doc.nets)) {
      const from = doc.blocks[net.from.block];
      const to = doc.blocks[net.to.block];
      expect(from).toBeDefined();
      expect(to).toBeDefined();
      expect(from?.ports.some((port) => port.id === net.from.port && port.direction === "output")).toBe(true);
      expect(to?.ports.some((port) => port.id === net.to.port && port.direction === "input")).toBe(true);
      expect(order.get(net.from.block) ?? -1).toBeLessThan(order.get(net.to.block) ?? -1);
    }
  });

  it("给部分 logic 块分配门外形，块名唯一", () => {
    const scenario = makeScenario({ blocks: 300, netsPerBlock: 2 }, 11);
    expect(scenario.gateCount).toBeGreaterThan(0);
    const gates = Object.values(scenario.doc.blocks).filter((block) => block.gate !== undefined);
    expect(gates).toHaveLength(scenario.gateCount);
    for (const block of gates) {
      expect(block.kind).toBe("logic");
    }
    const names = new Set(Object.values(scenario.doc.blocks).map((block) => block.name));
    expect(names.size).toBe(300);
  });

  it("assignGates 与 addDagNets 不修改传入文档", () => {
    const source = emptyDoc("immutable");
    const first = newBlock("logic", "a", { x: 0, y: 0 }, { id: "m1" });
    const second = newBlock("register", "b", { x: 300, y: 0 }, { id: "m2" });
    const doc: CanvasDoc = {
      ...source,
      blocks: { m1: first, m2: second },
      block_order: ["m1", "m2"],
      cursor: { block: 2, net: 0 },
    };
    const gated = assignGates(doc, 1);
    expect(doc.blocks["m1"]?.gate).toBeUndefined();
    expect(gated.doc.blocks["m1"]?.gate).toBeDefined();
    const wired = addDagNets(doc, seededRandom(3), 1);
    expect(Object.keys(doc.nets)).toHaveLength(0);
    expect(Object.keys(wired.nets)).toHaveLength(1);
    expect(wired.net_order).toEqual(["n1"]);
    expect(wired.cursor.net).toBe(1);
  });

  it("解析数量不一致时直接抛错，不返回半成品", () => {
    const scenario = makeScenario({ blocks: 50, netsPerBlock: 2 }, 5);
    expect(() => parseScenario(scenario.json, { blocks: 51, netsPerBlock: 2 })).toThrow(
      /expected 51 blocks/,
    );
    expect(() => parseScenario("{}", { blocks: 50, netsPerBlock: 2 })).toThrow(/parseDoc/);
  });
});
