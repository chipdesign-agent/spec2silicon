/**
 * rtl-structure@1 转换器的单元测试。
 *
 * 这里守住三条底线，页面层的测试无法替代：
 * 1. 读入必须严格——不像 rtl-structure@1 的数据一律返回 null，绝不部分接受。
 * 2. 往返必须保真——服务端写入侧表的 configuration 不能被画布吃掉。
 * 3. 预检必须逐条命中——服务端只会给一句汇总 422，定位靠这里。
 */
import { describe, expect, it } from "vitest";

import { docToStructure, readStructure, structureProblems } from "./structure";
import type { BlockExtras, StructureBlock, StructureDirection, StructureDocument, StructureNet, StructurePort } from "./structure";
import type { CanvasBlock, CanvasDoc, CanvasNet, CanvasPort } from "./types";

const DESIGN = "d".repeat(32);
const CHECKSUM = `sha256:${"a".repeat(64)}`;

function port(id: string, name: string, direction: StructureDirection, width = 8): StructurePort {
  return { id, name, direction, width };
}

function block(overrides: Partial<StructureBlock> & { id: string; name: string }): StructureBlock {
  return {
    parent_id: null,
    kind: "logic",
    x: 0,
    y: 0,
    width: 8,
    depth: null,
    io_direction: null,
    note: "",
    ports: [],
    collapsed: false,
    gate: null,
    configuration: {},
    external_source: null,
    ...overrides,
  };
}

function net(overrides: Partial<StructureNet> & { id: string }): StructureNet {
  return { scope_id: null, from: { block: "a", port: "p0" }, to: { block: "b", port: "p0" }, ...overrides };
}

function structureDoc(blocks: StructureBlock[], nets: StructureNet[], presence: "present" | "legacy_absent" = "present")
  : StructureDocument {
  const blockTable: Record<string, StructureBlock> = {};
  for (const item of blocks) blockTable[item.id] = item;
  const netTable: Record<string, StructureNet> = {};
  for (const item of nets) netTable[item.id] = item;
  return {
    schema: "rtl-structure@1",
    design_id: DESIGN,
    presence,
    blocks: blockTable,
    nets: netTable,
    block_order: blocks.map((item) => item.id),
    net_order: nets.map((item) => item.id),
    cursor: { block: blocks.length, net: nets.length },
  };
}

/** 一个可直接过预检的最小图：output → input，同 scope，同位宽。 */
function minimalBlocks(): StructureBlock[] {
  return [
    block({ id: "a", name: "driver", kind: "register", ports: [port("p0", "q", "output")] }),
    block({ id: "b", name: "sink", ports: [port("p0", "d", "input")] }),
  ];
}

describe("readStructure rejects anything that is not our own document", () => {
  it("refuses a wrong schema, foreign design id and non-objects", () => {
    const good = structureDoc(minimalBlocks(), []);
    expect(readStructure(null, { design: DESIGN })).toBeNull();
    expect(readStructure([], { design: DESIGN })).toBeNull();
    expect(readStructure({ ...good, schema: "rtl-structure@2" }, { design: DESIGN })).toBeNull();
    expect(readStructure({ ...good, design_id: "f".repeat(32) }, { design: DESIGN })).toBeNull();
    expect(readStructure({ ...good, design_id: "not-a-hex-id" }, { design: DESIGN })).toBeNull();
    expect(readStructure({ ...good, presence: "sometimes" }, { design: DESIGN })).toBeNull();
  });

  it("refuses a block whose table key does not match its id", () => {
    const value = { ...structureDoc(minimalBlocks(), []), block_order: ["a", "b"] };
    const tampered = JSON.parse(JSON.stringify(value)) as { blocks: Record<string, unknown> };
    tampered.blocks["z"] = tampered.blocks["a"];
    delete tampered.blocks["a"];
    expect(readStructure(tampered, { design: DESIGN })).toBeNull();
  });

  it("refuses a block that omits external_source instead of writing null", () => {
    // 服务端 Pydantic 总会显式输出该字段；缺字段说明这份数据不是我们写出去的。
    const value = JSON.parse(JSON.stringify(structureDoc(minimalBlocks(), []))) as {
      blocks: Record<string, Record<string, unknown>>;
    };
    delete value.blocks["a"]!.external_source;
    expect(readStructure(value, { design: DESIGN })).toBeNull();
  });

  it("refuses a malformed port, coordinate or cursor", () => {
    expect(readStructure(structureDoc([block({ id: "a", name: "bad-port",
      ports: [{ id: "p0", name: "1abc", direction: "input", width: 8 }] })], []),
      { design: DESIGN })).toBeNull();
    expect(readStructure(structureDoc([block({ id: "a", name: "far", x: 2_000_000 })], []),
      { design: DESIGN })).toBeNull();
    expect(readStructure({ ...structureDoc([block({ id: "a", name: "ok" })], []), cursor: { block: -1, net: 0 } },
      { design: DESIGN })).toBeNull();
  });

  it("refuses a non-array order list", () => {
    expect(readStructure({ ...structureDoc(minimalBlocks(), []), block_order: { 0: "a" } },
      { design: DESIGN })).toBeNull();
  });
});

describe("readStructure converts an editable document into a canvas", () => {
  it("maps blocks, nets, order and cursor without loss", () => {
    const source = structureDoc(minimalBlocks(), [net({ id: "n1" })]);
    const parsed = readStructure(source, { design: DESIGN });
    expect(parsed).not.toBeNull();
    expect(parsed?.unsupported).toEqual([]);
    const doc = parsed?.doc as CanvasDoc;
    expect(doc.schema).toBe(2);
    expect(doc.design).toBe(DESIGN);
    expect(doc.block_order).toEqual(["a", "b"]);
    expect(doc.net_order).toEqual(["n1"]);
    expect(Object.keys(doc.blocks)).toEqual(["a", "b"]);
    expect(doc.blocks["b"]?.ports[0]).toEqual({ id: "p0", name: "d", direction: "input", width: 8 });
    expect(doc.nets["n1"]).toEqual({ id: "n1", scope_id: null, from: { block: "a", port: "p0" },
      to: { block: "b", port: "p0" } });
  });

  it("keeps optional fields absent when the server sends nulls and empties", () => {
    const parsed = readStructure(structureDoc([block({ id: "a", name: "plain" })], []), { design: DESIGN });
    const item = parsed?.doc?.blocks["a"] as CanvasBlock;
    expect("depth" in item).toBe(false);
    expect("io_direction" in item).toBe(false);
    expect("note" in item).toBe(false);
    expect("gate" in item).toBe(false);
  });

  it("reads an empty legacy-absent draft as an editable empty canvas", () => {
    const parsed = readStructure(structureDoc([], [], "legacy_absent"), { design: DESIGN });
    expect(parsed?.doc).not.toBeNull();
    expect(Object.keys(parsed?.doc?.blocks ?? {})).toHaveLength(0);
    expect(parsed?.document.presence).toBe("legacy_absent");
  });

  it("appends ids that the server order forgot instead of dropping them", () => {
    const value = { ...structureDoc(minimalBlocks(), []), block_order: ["a"] };
    const parsed = readStructure(value, { design: DESIGN });
    expect(parsed?.doc?.block_order).toEqual(["a", "b"]);
  });
});

describe("readStructure records server-side extras so a save can give them back", () => {
  it("keeps configuration byte-for-byte through a round trip", () => {
    const configured = block({ id: "a", name: "driver", kind: "memory",
      ports: [port("p0", "q", "output")], configuration: { init_file: "rom.hex", depth: 256 } });
    const source = structureDoc([configured, block({ id: "b", name: "sink", ports: [port("p0", "d", "input")] })],
      [net({ id: "n1" })]);
    const parsed = readStructure(source, { design: DESIGN }) as NonNullable<ReturnType<typeof readStructure>>;
    const back = docToStructure(parsed.doc as CanvasDoc, { designId: DESIGN, extras: parsed.extras });
    expect(back).toEqual(source);
  });

  it("writes an empty configuration for blocks created in this session", () => {
    const parsed = readStructure(structureDoc(minimalBlocks(), []), { design: DESIGN });
    const doc = parsed?.doc as CanvasDoc;
    const added: CanvasBlock = { id: "c", parent_id: null, name: "fresh", kind: "logic", x: 10, y: 10,
      width: 8, ports: [], collapsed: false };
    const back = docToStructure({ ...doc, blocks: { ...doc.blocks, c: added }, block_order: [...doc.block_order, "c"] },
      { designId: DESIGN, extras: parsed?.extras as Record<string, BlockExtras> });
    expect(back.blocks["c"]).toMatchObject({ configuration: {}, external_source: null });
    expect(back.presence).toBe("present");
  });
});

describe("readStructure marks constructions the canvas cannot draw as unsupported", () => {
  const cases: Array<{ label: string; block: StructureBlock; expect: RegExp }> = [
    { label: "external kind", block: block({ id: "x", name: "ip", kind: "external" }),
      expect: /cannot draw/ },
    { label: "external binding", block: block({ id: "x", name: "ip",
      external_source: { path: "rtl/ip.sv", checksum: CHECKSUM, module: "ip_core" } }),
      expect: /pinned to external source/ },
    { label: "inout top direction", block: block({ id: "x", name: "bus", kind: "io", io_direction: "inout" }),
      expect: /inout top-level direction/ },
    { label: "inout port", block: block({ id: "x", name: "bus", ports: [port("p0", "io", "inout")] }),
      expect: /inout ports/ },
  ];

  for (const item of cases) {
    it(`reads "${item.label}" but returns no canvas`, () => {
      const parsed = readStructure(structureDoc([item.block], []), { design: DESIGN });
      expect(parsed?.doc).toBeNull();
      expect(parsed?.unsupported.join("\n")).toMatch(item.expect);
      // 仍然把原文档交回去：只读视图要展示真实内容，不能只剩一个错误。
      expect(parsed?.document.blocks["x"]).toBeDefined();
    });
  }

  it("collects every blocker in one pass", () => {
    const parsed = readStructure(structureDoc([
      block({ id: "x", name: "ip", kind: "external" }),
      block({ id: "y", name: "bus", io_direction: "inout" }),
    ], []), { design: DESIGN });
    expect(parsed?.unsupported).toHaveLength(2);
  });
});

describe("readStructure separates editor limits from server rejections", () => {
  it("records caveats for fields the inspector will clamp", () => {
    const parsed = readStructure(structureDoc([
      block({ id: "a", name: "wide", width: 4096, note: "n".repeat(240),
        ports: Array.from({ length: 30 }, (_blank, index) => port(`p${index}`, `p${index}`, "input", 1)) }),
      block({ id: "b", name: "odd", x: 12.5, y: 8 }),
    ], []), { design: DESIGN });
    const caveats = parsed?.caveats ?? [];
    expect(caveats.join("\n")).toMatch(/truncates it to 200/);
    expect(caveats.join("\n")).toMatch(/clamps it to 1024/);
    expect(caveats.join("\n")).toMatch(/refuses to add more than 24/);
    expect(caveats.join("\n")).toMatch(/fractional coordinates/);
    // caveats 不进 unsupported：画布必须仍然可编辑。
    expect(parsed?.unsupported).toEqual([]);
    expect(parsed?.doc).not.toBeNull();
  });

  it("flags a long name but still draws the block", () => {
    const parsed = readStructure(structureDoc([block({ id: "a", name: `n${"x".repeat(60)}` })], []),
      { design: DESIGN });
    expect(parsed?.caveats.join("\n")).toMatch(/truncates it to 40/);
    expect(parsed?.doc).not.toBeNull();
  });
});

describe("structureProblems finds what the server would reject", () => {
  const clean = (): CanvasDoc => {
    const parsed = readStructure(structureDoc(minimalBlocks(), [net({ id: "n1" })]), { design: DESIGN });
    return parsed?.doc as CanvasDoc;
  };

  it("accepts a canvas that mirrors the server document", () => {
    expect(structureProblems(clean(), { designId: DESIGN })).toEqual([]);
  });

  it("rejects an unknown design id", () => {
    expect(structureProblems(clean(), { designId: "short" }).join("\n"))
      .toMatch(/must be 32 lowercase hex characters/);
  });

  it("rejects a net whose endpoints sit in different scopes", () => {
    const doc = clean();
    const child: CanvasBlock = { id: "c", parent_id: "b", name: "inner", kind: "logic", x: 40, y: 40,
      width: 8, ports: [{ id: "p0", name: "o", direction: "output", width: 8 }], collapsed: false };
    const crossing: CanvasNet = { id: "n2", scope_id: null, from: { block: "c", port: "p0" },
      to: { block: "a", port: "p0" } };
    const problems = structureProblems({
      ...doc,
      blocks: { ...doc.blocks, c: child },
      block_order: [...doc.block_order, "c"],
      nets: { ...doc.nets, n2: crossing },
      net_order: [...doc.net_order, "n2"],
    }, { designId: DESIGN }).join("\n");
    expect(problems).toMatch(/crosses a hierarchy boundary/);
  });

  it("rejects a width mismatch, a reversed direction and a double driver", () => {
    const doc = clean();
    const narrow: CanvasBlock = { ...doc.blocks["b"] as CanvasBlock,
      ports: [{ id: "p0", name: "d", direction: "input", width: 4 } as CanvasPort] };
    const problems = structureProblems({ ...doc, blocks: { ...doc.blocks, b: narrow } },
      { designId: DESIGN }).join("\n");
    expect(problems).toMatch(/width mismatch driver.q \(8\) -> sink.d \(4\)/);

    const flipped: CanvasBlock = { ...doc.blocks["b"] as CanvasBlock,
      ports: [{ id: "p0", name: "d", direction: "output", width: 8 }] };
    expect(structureProblems({ ...doc, blocks: { ...doc.blocks, b: flipped } }, { designId: DESIGN }).join("\n"))
      .toMatch(/target port sink.d must be an input/);

    const second: CanvasNet = { id: "n2", scope_id: null, from: { block: "a", port: "p0" },
      to: { block: "b", port: "p0" } };
    expect(structureProblems({ ...doc, nets: { ...doc.nets, n2: second }, net_order: [...doc.net_order, "n2"] },
      { designId: DESIGN }).join("\n")).toMatch(/driven more than once/);
  });

  it("rejects a dangling endpoint left behind by a deleted block", () => {
    const doc = clean();
    const { b: removedBlock, ...rest } = doc.blocks;
    expect(removedBlock).toBeDefined();
    expect(structureProblems({ ...doc, blocks: rest }, { designId: DESIGN }).join("\n"))
      .toMatch(/target endpoint b.p0 no longer exists/);
  });

  it("rejects two blocks with the same name under one parent", () => {
    const doc = clean();
    const twin: CanvasBlock = { id: "c", parent_id: null, name: "sink", kind: "logic", x: 1, y: 1,
      width: 8, ports: [], collapsed: false };
    expect(structureProblems({ ...doc, blocks: { ...doc.blocks, c: twin }, block_order: [...doc.block_order, "c"] },
      { designId: DESIGN }).join("\n")).toMatch(/used twice under the same parent/);
  });

  it("rejects a parent cycle", () => {
    const doc = clean();
    const a = { ...(doc.blocks["a"] as CanvasBlock), parent_id: "b" };
    const b = { ...(doc.blocks["b"] as CanvasBlock), parent_id: "a" };
    expect(structureProblems({ ...doc, blocks: { ...doc.blocks, a, b } }, { designId: DESIGN }).join("\n"))
      .toMatch(/has a cycle/);
  });

  it("rejects an io block without a direction and a bad identifier", () => {
    const doc = clean();
    const io: CanvasBlock = { id: "c", parent_id: null, name: "pin", kind: "io", x: 0, y: 0,
      width: 1, ports: [], collapsed: false };
    const broken: CanvasBlock = { id: "d", parent_id: null, name: "9bad", kind: "logic", x: 0, y: 0,
      width: 1, ports: [], collapsed: false };
    const problems = structureProblems({ ...doc, blocks: { ...doc.blocks, c: io, d: broken },
      block_order: [...doc.block_order, "c", "d"] }, { designId: DESIGN }).join("\n");
    expect(problems).toMatch(/an io block must declare its top-level direction/);
    expect(problems).toMatch(/name must match/);
  });

  it("rejects an order list that forgets a block", () => {
    const doc = clean();
    expect(structureProblems({ ...doc, block_order: ["a"] }, { designId: DESIGN }).join("\n"))
      .toMatch(/block_order is missing "b"/);
  });

  it("rejects a side table that carries an external binding back onto a drawn block", () => {
    const doc = clean();
    const extras: Record<string, BlockExtras> = {
      a: { configuration: {}, external_source: { path: "rtl/ip.sv", checksum: CHECKSUM, module: "ip" } },
    };
    expect(structureProblems(doc, { designId: DESIGN, extras }).join("\n"))
      .toMatch(/only an external block may carry an external source/);
  });

  it("rejects a configuration blob beyond the server budget", () => {
    const doc = clean();
    const big: Record<string, unknown> = {};
    for (let index = 0; index < 70; index += 1) big[`k${index}`] = "v".repeat(200);
    const extras: Record<string, BlockExtras> = { a: { configuration: big, external_source: null } };
    const problems = structureProblems(doc, { designId: DESIGN, extras }).join("\n");
    expect(problems).toMatch(/configuration has more than 64 keys/);
    expect(problems).toMatch(/configuration exceeds 8 KiB/);
  });
});
