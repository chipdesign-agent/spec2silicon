/**
 * 补丁式撤销栈契约：至少 50 步、批量操作整体回滚、删除带线一起恢复、
 * 连续输入按 key 与时间窗合并、新的编辑清空 redo。
 */
import { describe, expect, it } from "vitest";

import { emptyDoc } from "./doc";
import {
  HISTORY_LIMIT,
  applyRedo,
  applyUndo,
  canRedo,
  canUndo,
  commit,
  createHistory,
  historyState,
  type History,
} from "./history";
import {
  addBlockOps,
  applyOps,
  connectOps,
  deleteBlocksOps,
  moveBlocksOps,
  patchBlockOps,
  type Op,
} from "./ops";
import type { CanvasDoc } from "./types";

function withTwoBlocks(): CanvasDoc {
  let doc = emptyDoc("fifo");
  const first = addBlockOps(doc, null, "register", { x: 0, y: 0 }, { name: "src", width: 8 });
  doc = applyOps(doc, first.ops);
  const second = addBlockOps(doc, null, "register", { x: 300, y: 0 }, { name: "dst", width: 8 });
  return applyOps(doc, second.ops);
}

interface Edit {
  doc: CanvasDoc;
  history: History;
}

function record(state: Edit, label: string, ops: Op[], options: Parameters<typeof commit>[3] = {}): Edit {
  if (ops.length === 0) {
    return state;
  }
  return {
    doc: applyOps(state.doc, ops),
    history: commit(state.history, label, ops, options),
  };
}

function undo(state: Edit): Edit {
  const result = applyUndo(state.doc, state.history);
  return result === null ? state : { doc: result.doc, history: result.history };
}

function redo(state: Edit): Edit {
  const result = applyRedo(state.doc, state.history);
  return result === null ? state : { doc: result.doc, history: result.history };
}

describe("history", () => {
  it("undoes and redoes a move patch", () => {
    const doc = withTwoBlocks();
    const [first] = Object.values(doc.blocks);
    if (first === undefined) {
      return;
    }
    const start: Edit = { doc, history: createHistory() };
    const moved = record(start, "Move block", moveBlocksOps(doc, [{ block_id: first.id, x: 80, y: 40 }]));
    expect(moved.doc.blocks[first.id]?.x).toBe(80);
    expect(historyState(moved.history).undoLabel).toBe("Move block");

    const back = undo(moved);
    expect(back.doc.blocks[first.id]?.x).toBe(0);
    expect(canRedo(back.history)).toBe(true);

    const forward = redo(back);
    expect(forward.doc.blocks[first.id]?.x).toBe(80);
    expect(canUndo(forward.history)).toBe(true);
  });

  it("keeps at least 50 steps and drops the oldest beyond the limit", () => {
    expect(HISTORY_LIMIT).toBeGreaterThanOrEqual(50);
    const doc = withTwoBlocks();
    const [first] = Object.values(doc.blocks);
    if (first === undefined) {
      return;
    }
    let state: Edit = { doc, history: createHistory() };
    for (let step = 1; step <= 60; step += 1) {
      state = record(state, `Move ${step}`, moveBlocksOps(state.doc, [
        { block_id: first.id, x: step * 10, y: 0 },
      ]));
    }
    expect(state.history.past).toHaveLength(60);
    expect(state.doc.blocks[first.id]?.x).toBe(600);
    for (let step = 0; step < 60; step += 1) {
      state = undo(state);
    }
    expect(state.doc.blocks[first.id]?.x).toBe(0);
    expect(canUndo(state.history)).toBe(false);
    expect(undo(state)).toBe(state);

    let capped: Edit = { doc: withTwoBlocks(), history: createHistory(3) };
    for (let step = 1; step <= 5; step += 1) {
      capped = record(capped, `Move ${step}`, moveBlocksOps(capped.doc, [
        { block_id: first.id, x: step * 10, y: 0 },
      ]));
    }
    expect(capped.history.past).toHaveLength(3);
  });

  it("restores a deleted block together with its nets", () => {
    const base = withTwoBlocks();
    const [source, sink] = Object.values(base.blocks);
    if (source === undefined || sink === undefined) {
      return;
    }
    const outPort = source.ports.find((port) => port.direction === "output")?.id ?? "";
    const inPort = sink.ports.find((port) => port.direction === "input")?.id ?? "";
    const connected = connectOps(base, null, { block: source.id, port: outPort }, {
      block: sink.id,
      port: inPort,
    });
    const wired = applyOps(base, connected.ops);
    const state: Edit = { doc: wired, history: createHistory() };
    const removed = record(state, "Delete block", deleteBlocksOps(wired, [sink.id]));
    expect(Object.keys(removed.doc.blocks)).toHaveLength(1);
    expect(Object.keys(removed.doc.nets)).toHaveLength(0);

    const restored = undo(removed);
    expect(restored.doc.blocks[sink.id]).toBeDefined();
    expect(Object.keys(restored.doc.nets)).toHaveLength(1);
    expect(restored.doc.net_order).toHaveLength(1);
  });

  it("undoes a batch in reverse order", () => {
    const doc = withTwoBlocks();
    const [first, second] = Object.values(doc.blocks);
    if (first === undefined || second === undefined) {
      return;
    }
    const state: Edit = { doc, history: createHistory() };
    const batch: Op[] = [
      ...moveBlocksOps(doc, [{ block_id: first.id, x: 10, y: 10 }]),
      ...patchBlockOps(doc, second.id, { name: "renamed" }),
    ];
    const applied = record(state, "Batch edit", batch);
    expect(applied.doc.blocks[second.id]?.name).toBe("renamed");
    const back = undo(applied);
    expect(back.doc.blocks[second.id]?.name).toBe("dst");
    expect(back.doc.blocks[first.id]?.x).toBe(0);
  });

  it("merges consecutive typing but keeps a separate drag step", () => {
    const doc = withTwoBlocks();
    const [first] = Object.values(doc.blocks);
    if (first === undefined) {
      return;
    }
    let state: Edit = { doc, history: createHistory() };
    state = record(state, "Rename", patchBlockOps(state.doc, first.id, { name: "a" }), {
      key: `name:${first.id}`,
      now: 1_000,
    });
    state = record(state, "Rename", patchBlockOps(state.doc, first.id, { name: "ab" }), {
      key: `name:${first.id}`,
      now: 1_200,
    });
    state = record(state, "Rename", patchBlockOps(state.doc, first.id, { name: "abc" }), {
      key: `name:${first.id}`,
      now: 1_400,
    });
    expect(state.doc.blocks[first.id]?.name).toBe("abc");
    expect(state.history.past).toHaveLength(1);

    const back = undo(state);
    expect(back.doc.blocks[first.id]?.name).toBe("src");
    expect(back.history.past).toHaveLength(0);

    state = record({ doc, history: createHistory() }, "Move", moveBlocksOps(doc, [
      { block_id: first.id, x: 100, y: 0 },
    ]), { key: "move:m1", now: 2_000 });
    state = record(state, "Move", moveBlocksOps(state.doc, [
      { block_id: first.id, x: 140, y: 0 },
    ]), { key: "move:m1", now: 2_100 });
    expect(state.history.past).toHaveLength(1);
    state = record(state, "Move", moveBlocksOps(state.doc, [
      { block_id: first.id, x: 180, y: 0 },
    ]), { key: "move:m1", now: 4_000 });
    expect(state.history.past).toHaveLength(2);
  });

  it("clears redo after a new edit and ignores empty patches", () => {
    const doc = withTwoBlocks();
    const [first] = Object.values(doc.blocks);
    if (first === undefined) {
      return;
    }
    let state: Edit = { doc, history: createHistory() };
    state = record(state, "Rename", patchBlockOps(doc, first.id, { name: "one" }));
    state = undo(state);
    expect(canRedo(state.history)).toBe(true);
    state = record(state, "Move", moveBlocksOps(state.doc, [
      { block_id: first.id, x: 60, y: 60 },
    ]));
    expect(canRedo(state.history)).toBe(false);
    const unchanged = record(state, "Noop", patchBlockOps(state.doc, first.id, { name: "src" }));
    expect(unchanged.history.past).toHaveLength(state.history.past.length);
  });
});
