/**
 * 补丁式撤销栈。
 *
 * 一条记录 = { ops, inverse }：正着应用是重做，应用 inverse 是撤销。
 * 不带整图快照，所以 10k 块规模下撤销一次删除只是重新插入被删的那几个对象。
 * 连续输入（改名/位宽）通过 coalesceKey + 时间窗合并，拖拽由调用方在抬手时
 * 只提交一条 move 补丁。
 */
import { applyOps, invertOps, type Op } from "./ops";
import type { CanvasDoc } from "./types";

export const HISTORY_LIMIT = 100;
export const COALESCE_WINDOW_MS = 600;

export interface HistoryEntry {
  label: string;
  ops: Op[];
  inverse: Op[];
  at: number;
  key?: string;
}

export interface History {
  past: HistoryEntry[];
  future: HistoryEntry[];
  limit: number;
}

export interface CommitOptions {
  key?: string;
  now?: number;
  limit?: number;
  coalesceMs?: number;
}

export function createHistory(limit: number = HISTORY_LIMIT): History {
  return { past: [], future: [], limit };
}

export function commit(
  history: History,
  label: string,
  ops: readonly Op[],
  options: CommitOptions = {},
): History {
  if (ops.length === 0) {
    return history;
  }
  const now = options.now ?? Date.now();
  const limit = options.limit ?? history.limit;
  const window = options.coalesceMs ?? COALESCE_WINDOW_MS;
  const entry: HistoryEntry = {
    label,
    ops: [...ops],
    inverse: invertOps(ops),
    at: now,
    ...(options.key === undefined ? {} : { key: options.key }),
  };
  const last = history.past[history.past.length - 1];
  const canMerge =
    options.key !== undefined
    && last !== undefined
    && last.key === options.key
    && now - last.at <= window;
  if (canMerge && last !== undefined) {
    const merged: HistoryEntry = {
      label,
      ops: [...last.ops, ...entry.ops],
      inverse: [...entry.inverse, ...last.inverse],
      at: now,
      key: options.key,
    };
    return {
      past: [...history.past.slice(0, -1), merged].slice(-Math.max(1, limit)),
      future: [],
      limit,
    };
  }
  return {
    past: [...history.past, entry].slice(-Math.max(1, limit)),
    future: [],
    limit,
  };
}

export interface HistoryStep {
  history: History;
  entry: HistoryEntry;
}

export function undo(history: History): HistoryStep | null {
  const entry = history.past[history.past.length - 1];
  if (entry === undefined) {
    return null;
  }
  return {
    entry,
    history: {
      past: history.past.slice(0, -1),
      future: [entry, ...history.future],
      limit: history.limit,
    },
  };
}

export function redo(history: History): HistoryStep | null {
  const entry = history.future[0];
  if (entry === undefined) {
    return null;
  }
  return {
    entry,
    history: {
      past: [...history.past, entry],
      future: history.future.slice(1),
      limit: history.limit,
    },
  };
}

export interface UndoResult {
  doc: CanvasDoc;
  history: History;
  label: string;
}

export function applyUndo(doc: CanvasDoc, history: History): UndoResult | null {
  const step = undo(history);
  if (step === null) {
    return null;
  }
  return {
    doc: applyOps(doc, step.entry.inverse),
    history: step.history,
    label: step.entry.label,
  };
}

export function applyRedo(doc: CanvasDoc, history: History): UndoResult | null {
  const step = redo(history);
  if (step === null) {
    return null;
  }
  return {
    doc: applyOps(doc, step.entry.ops),
    history: step.history,
    label: step.entry.label,
  };
}

export function canUndo(history: History): boolean {
  return history.past.length > 0;
}

export function canRedo(history: History): boolean {
  return history.future.length > 0;
}

export interface HistoryState {
  undoLabel: string | null;
  redoLabel: string | null;
  undoDepth: number;
  redoDepth: number;
}

export function historyState(history: History): HistoryState {
  const undoEntry = history.past[history.past.length - 1];
  const redoEntry = history.future[0];
  return {
    undoLabel: undoEntry?.label ?? null,
    redoLabel: redoEntry?.label ?? null,
    undoDepth: history.past.length,
    redoDepth: history.future.length,
  };
}
