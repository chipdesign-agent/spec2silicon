/**
 * 补丁式编辑契约：删除块连级联线一起记录、粘贴重映射 id、
 * 连线规则与渲染高亮共用一套判定、吸附不改变相对间距。
 */
import { describe, expect, it } from "vitest";

import {
  addBlockOps,
  addPortOps,
  applyOps,
  connectionCheck,
  connectOps,
  copyBlocks,
  deleteBlocksOps,
  deleteNetOps,
  duplicateBlocks,
  invertOps,
  moveBlocksOps,
  pasteClipboard,
  removePortOps,
  snapMoves,
  type Op,
} from "./ops";
import { emptyDoc } from "./doc";
import type { CanvasBlock, CanvasDoc } from "./types";

function apply(doc: CanvasDoc, ops: readonly Op[]): CanvasDoc {
  return applyOps(doc, ops);
}

function portId(block: CanvasBlock, direction: "input" | "output", index = 0): string {
  const ports = block.ports.filter((port) => port.direction === direction);
  const port = ports[index];
  if (port === undefined) {
    throw new Error(`block ${block.id} has no ${direction} port ${index}`);
  }
  return port.id;
}

function twoBlocks(): CanvasDoc {
  let doc = emptyDoc("fifo");
  const first = addBlockOps(doc, null, "register", { x: 0, y: 0 }, { name: "src", width: 8 });
  expect(first.error).toBeNull();
  doc = apply(doc, first.ops);
  const second = addBlockOps(doc, null, "register", { x: 300, y: 0 }, { name: "dst", width: 16 });
  expect(second.error).toBeNull();
  return apply(doc, second.ops);
}

describe("block editing", () => {
  it("keeps the scope owner and refuses duplicate names", () => {
    let doc = emptyDoc("fifo");
    const parent = addBlockOps(doc, null, "logic", { x: 0, y: 0 }, { name: "box" });
    doc = apply(doc, parent.ops);
    expect(parent.block).not.toBeNull();
    const owner = parent.block?.id ?? "";
    const child = addBlockOps(doc, owner, "register", { x: 10, y: 10 }, { name: "box" });
    doc = apply(doc, child.ops);
    expect(child.block?.parent_id).toBe(owner);
    expect(child.block?.name).toBe("box");
    const sibling = addBlockOps(doc, owner, "register", { x: 30, y: 10 }, { name: "box" });
    expect(sibling.block?.name).toBe("box_2");
  });

  it("deletes a block together with its nets in one reversible patch", () => {
    const doc = twoBlocks();
    const [source, sink] = Object.values(doc.blocks);
    expect(source).toBeDefined();
    expect(sink).toBeDefined();
    if (source === undefined || sink === undefined) {
      return;
    }
    const connected = connectOps(doc, null, { block: source.id, port: portId(source, "output") }, {
      block: sink.id,
      port: portId(sink, "input"),
    });
    expect(connected.error).toBeNull();
    const withNet = apply(doc, connected.ops);
    expect(Object.keys(withNet.nets)).toHaveLength(1);

    const removal = deleteBlocksOps(withNet, [sink.id]);
    expect(removal).toHaveLength(1);
    expect(removal[0]?.type === "remove_blocks" && removal[0].nets).toHaveLength(1);
    const removed = apply(withNet, removal);
    expect(removed.blocks[sink.id]).toBeUndefined();
    expect(Object.keys(removed.nets)).toHaveLength(0);

    const restored = apply(removed, invertOps(removal));
    expect(restored.blocks[sink.id]?.x).toBe(sink.x);
    expect(Object.keys(restored.nets)).toHaveLength(1);
    expect(restored.net_order).toHaveLength(1);
  });

  it("restores a removed port and its nets", () => {
    const doc = twoBlocks();
    const [source, sink] = Object.values(doc.blocks);
    if (source === undefined || sink === undefined) {
      return;
    }
    const port = portId(sink, "input");
    const connected = connectOps(doc, null, { block: source.id, port: portId(source, "output") }, {
      block: sink.id,
      port,
    });
    const withNet = apply(doc, connected.ops);
    const removal = removePortOps(withNet, sink.id, port);
    const removed = apply(withNet, removal);
    expect(removed.blocks[sink.id]?.ports.some((item) => item.id === port)).toBe(false);
    expect(Object.keys(removed.nets)).toHaveLength(0);
    const restored = apply(removed, invertOps(removal));
    expect(restored.blocks[sink.id]?.ports.some((item) => item.id === port)).toBe(true);
    expect(Object.keys(restored.nets)).toHaveLength(1);
  });

  it("only records move patches that actually change a position", () => {
    const doc = twoBlocks();
    const [first] = Object.values(doc.blocks);
    if (first === undefined) {
      return;
    }
    expect(moveBlocksOps(doc, [{ block_id: first.id, x: first.x, y: first.y }])).toHaveLength(0);
    const ops = moveBlocksOps(doc, [{ block_id: first.id, x: 12.4, y: -5 }]);
    expect(ops[0]?.type).toBe("move_blocks");
    const moved = apply(doc, ops);
    expect(moved.blocks[first.id]?.x).toBe(12);
    expect(moved.blocks[first.id]?.y).toBe(0);
  });

  it("adds and removes nets through the same primitive", () => {
    const doc = twoBlocks();
    const [source, sink] = Object.values(doc.blocks);
    if (source === undefined || sink === undefined) {
      return;
    }
    const connected = connectOps(doc, null, { block: source.id, port: portId(source, "output") }, {
      block: sink.id,
      port: portId(sink, "input"),
    });
    const net = connected.net;
    expect(net?.id).toBe("n1");
    const withNet = apply(doc, connected.ops);
    const removal = deleteNetOps(withNet, "n1");
    expect(apply(withNet, removal).nets["n1"]).toBeUndefined();
    expect(apply(apply(withNet, removal), invertOps(removal)).nets["n1"]).toBeDefined();
  });
});

describe("connection rules", () => {
  it("allows a width mismatch but reports it", () => {
    const doc = twoBlocks();
    const [source, sink] = Object.values(doc.blocks);
    if (source === undefined || sink === undefined) {
      return;
    }
    const check = connectionCheck(doc, null, { block: source.id, port: portId(source, "output") }, {
      block: sink.id,
      port: portId(sink, "input"),
    });
    expect(check.ok).toBe(true);
    expect(check.widthMismatch).toBe(true);
    expect(check.from).toEqual({ block: source.id, port: portId(source, "output") });
  });

  it("rejects same-block, same-direction and duplicate connections", () => {
    const doc = twoBlocks();
    const [source, sink] = Object.values(doc.blocks);
    if (source === undefined || sink === undefined) {
      return;
    }
    const sameBlock = connectionCheck(doc, null, { block: source.id, port: portId(source, "output") }, {
      block: source.id,
      port: portId(source, "input"),
    });
    expect(sameBlock.ok).toBe(false);

    const sameDirection = connectionCheck(doc, null, { block: source.id, port: portId(source, "output") }, {
      block: sink.id,
      port: portId(sink, "output"),
    });
    expect(sameDirection.ok).toBe(false);

    const connected = connectOps(doc, null, { block: source.id, port: portId(source, "output") }, {
      block: sink.id,
      port: portId(sink, "input"),
    });
    const withNet = apply(doc, connected.ops);
    const duplicate = connectOps(withNet, null, { block: source.id, port: portId(source, "output") }, {
      block: sink.id,
      port: portId(sink, "input"),
    });
    expect(duplicate.error).toBe("That connection already exists.");
  });

  it("accepts a dragged connection from either end", () => {
    const doc = twoBlocks();
    const [source, sink] = Object.values(doc.blocks);
    if (source === undefined || sink === undefined) {
      return;
    }
    const reversed = connectionCheck(doc, null, { block: sink.id, port: portId(sink, "input") }, {
      block: source.id,
      port: portId(source, "output"),
    });
    expect(reversed.ok).toBe(true);
    expect(reversed.from).toEqual({ block: source.id, port: portId(source, "output") });
  });

  it("adds a port with a fresh id and rejects an empty name", () => {
    const doc = twoBlocks();
    const [block] = Object.values(doc.blocks);
    if (block === undefined) {
      return;
    }
    const ok = addPortOps(doc, block.id, { name: "extra", direction: "input", width: 4 });
    expect(ok.error).toBeNull();
    const withPort = apply(doc, ok.ops);
    expect(withPort.blocks[block.id]?.ports.some((port) => port.name === "extra")).toBe(true);
    const empty = addPortOps(doc, block.id, { name: "  ", direction: "input", width: 1 });
    expect(empty.error).not.toBeNull();
  });
});

describe("clipboard", () => {
  function wiredPair(): CanvasDoc {
    const doc = twoBlocks();
    const [source, sink] = Object.values(doc.blocks);
    if (source === undefined || sink === undefined) {
      return doc;
    }
    const connected = connectOps(doc, null, { block: source.id, port: portId(source, "output") }, {
      block: sink.id,
      port: portId(sink, "input"),
    });
    return apply(doc, connected.ops);
  }

  it("copies only internal nets and remaps ids on paste", () => {
    const doc = wiredPair();
    const ids = Object.keys(doc.blocks);
    const clipboard = copyBlocks(doc, ids);
    expect(clipboard.blocks).toHaveLength(2);
    expect(clipboard.nets).toHaveLength(1);

    const pasted = pasteClipboard(doc, null, clipboard, { x: 40, y: 40 });
    expect(pasted.error).toBeNull();
    expect(pasted.blockIds).toEqual(["m3", "m4"]);
    const next = apply(doc, pasted.ops);
    expect(Object.keys(next.blocks)).toHaveLength(4);
    expect(Object.keys(next.nets)).toHaveLength(2);
    const newNet = next.nets["n2"];
    expect(newNet?.from.block).toBe("m3");
    expect(newNet?.to.block).toBe("m4");
    const [origin] = Object.values(doc.blocks);
    expect(next.blocks["m3"]?.x).toBe((origin?.x ?? 0) + 40);
  });

  it("duplicates a selection and drops nets whose other end is outside it", () => {
    const doc = wiredPair();
    const [first] = Object.values(doc.blocks);
    if (first === undefined) {
      return;
    }
    const result = duplicateBlocks(doc, null, [first.id]);
    const next = apply(doc, result.ops);
    expect(Object.keys(next.blocks)).toHaveLength(3);
    expect(Object.keys(next.nets)).toHaveLength(1);
  });
});

describe("snapMoves", () => {
  it("snaps to the grid without collapsing relative spacing", () => {
    const snapped = snapMoves(
      [
        { block_id: "a", x: 13, y: 27 },
        { block_id: "b", x: 53, y: 27 },
      ],
      20,
    );
    expect(snapped).toEqual([
      { block_id: "a", x: 20, y: 20 },
      { block_id: "b", x: 60, y: 20 },
    ]);
    expect(snapped[1]!.x - snapped[0]!.x).toBe(40);
  });
});
