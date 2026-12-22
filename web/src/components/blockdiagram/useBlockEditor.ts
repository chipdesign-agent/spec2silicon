/**
 * 画布编辑器的状态与命令层：React 组件只负责渲染和指针事件，
 * 文档变更、撤销栈、草稿保存、自动布局全部在这里收口。
 *
 * 约定：
 * - 每次编辑走「构造 Op → applyOps → syncSceneIndex → commit(history)」，不产整图快照；
 * - 拖拽过程只更新文档不进撤销栈，抬手时提交一条 move 补丁；
 * - 草稿保存 400ms 防抖，写失败常驻状态栏错误，不静默改道；
 * - 删除块会级联删除后代，否则 parent_id 悬空会让下次加载整张拒绝。
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import {
  BLOCK_WIDTH,
  GRID_STEP,
  ancestorPath,
  blockHeight,
  docFromLegacy,
  exportDoc,
  listBlocks,
  listNets,
} from "../../lib/blockdiagram/doc";
import { createDraftStore, type DraftStore } from "../../lib/blockdiagram/drafts";
import {
  applyRedo,
  applyUndo,
  canRedo,
  canUndo,
  commit,
  createHistory,
  historyState,
  type History,
} from "../../lib/blockdiagram/history";
import { layeredLayout, layoutMoves } from "../../lib/blockdiagram/layout";
import { countIssues, lintScope } from "../../lib/blockdiagram/lint";
import {
  addBlockOps,
  addPortOps,
  applyOps,
  connectOps,
  copyBlocks,
  deleteBlocksOps,
  deleteNetOps,
  duplicateBlocks,
  moveBlocksOps,
  pasteClipboard,
  patchBlockOps,
  removePortOps,
  snapMoves,
  toggleCollapsedOps,
  type BlockPatch,
  type Op,
} from "../../lib/blockdiagram/ops";
import { buildSceneIndex, syncSceneIndex, type SceneIndex } from "../../lib/blockdiagram/spatial";
import type {
  CanvasBlock,
  CanvasDoc,
  CanvasIssue,
  CanvasNet,
  Clipboard,
  IssueCounts,
  Point,
  Rect,
  Selection,
  Viewport,
} from "../../lib/blockdiagram/types";
import {
  blocksBounds,
  fitTo,
  fitToReadable,
  MIN_ZOOM,
  MAX_ZOOM,
  panBy,
  snapPoint,
  viewportCenter,
  zoomAt,
  zoomPercent,
} from "../../lib/blockdiagram/viewport";
import { createWorkerTaskRunner, type WorkerPort } from "../../lib/blockdiagram/worker/client";
import type { TaskRunner } from "../../lib/blockdiagram/worker/protocol";
import type { HoverState, PortHit, SymbolStyle } from "../../lib/blockdiagram/render/types";
import { emptyHover } from "../../lib/blockdiagram/render/types";
import {
  clearSelection,
  pruneSelection,
  selectBlockIds,
  selectOnlyBlock,
} from "../../lib/blockdiagram/selection";
import { draftForDesign, type ModuleKind, type PortDirection } from "../../lib/rtlDesign";

export const DESIGN_IDS = ["fifo", "async_fifo", "apb", "uart", "spi", "axi_lite"] as const;
export type DesignId = (typeof DESIGN_IDS)[number];

const SAVE_DEBOUNCE_MS = 400;
const LINT_DEBOUNCE_MS = 250;
/** 草稿读取超时：IndexedDB 被其他标签页阻塞时不把页面卡在 loading。 */
const DRAFT_LOAD_TIMEOUT_MS = 3000;
const LAYOUT_OPTIONS = { columnGap: 130, rowGap: 64, origin: { x: 60, y: 60 } };
const DEFAULT_SIZE = { width: 1200, height: 820 };

export type SaveState = "loading" | "saved" | "saving" | "dirty" | "error";

export interface PendingWire {
  block: string;
  port: string;
  direction: PortDirection;
}

export interface EditorSnapshot {
  readonly doc: CanvasDoc;
  readonly scopeId: string | null;
  readonly index: SceneIndex;
}

export interface BlockEditor {
  doc: CanvasDoc;
  design: DesignId;
  scopeId: string | null;
  scopePath: CanvasBlock[];
  selection: Selection;
  hover: HoverState;
  viewport: { x: number; y: number; k: number };
  /** 画布 CSS 尺寸；Minimap 与“居中到世界点”需要同一份几何。 */
  viewportSize: { width: number; height: number };
  zoomPercent: number;
  style: SymbolStyle;
  showGrid: boolean;
  showNetNames: boolean;
  issues: CanvasIssue[];
  issueCounts: IssueCounts;
  pending: PendingWire | null;
  notice: string | null;
  saveState: SaveState;
  saveError: string | null;
  draftSource: string;
  layoutRunning: boolean;
  undoLabel: string | null;
  redoLabel: string | null;
  canUndo: boolean;
  canRedo: boolean;
  blocks: CanvasBlock[];
  nets: CanvasNet[];
  selectedBlocks: CanvasBlock[];
  selectedNet: CanvasNet | null;
  index: SceneIndex;
  snapshot(): EditorSnapshot;

  setDesign(design: DesignId): void;
  setScope(scopeId: string | null): void;
  setSelection(selection: Selection): void;
  setHover(hover: HoverState): void;
  setStyle(style: SymbolStyle): void;
  setShowGrid(show: boolean): void;
  setShowNetNames(show: boolean): void;
  setViewportSize(width: number, height: number): void;
  dismissNotice(): void;

  addBlock(kind: ModuleKind, ioDirection?: PortDirection): void;
  /** 在指定世界坐标放置块（工具栏的放置工具）；位置会吸附到网格。 */
  addBlockAt(kind: ModuleKind, at: Point, ioDirection?: PortDirection): void;
  patchBlock(blockId: string, patch: BlockPatch, coalesce?: string): void;
  addPort(blockId: string, port: { name: string; direction: PortDirection; width: number }): string | null;
  removePort(blockId: string, portId: string): void;
  removeNet(netId: string): void;
  toggleCollapsed(blockId: string): void;
  deleteSelection(): void;
  copySelection(): void;
  paste(): void;
  duplicateSelection(): void;
  selectAll(): void;

  clickPort(hit: PortHit): void;
  cancelPending(): void;
  moveLive(moves: ReadonlyArray<{ block_id: string; x: number; y: number }>): void;
  commitMove(origins: ReadonlyArray<{ block_id: string; x: number; y: number }>): void;
  selectInRect(rect: { x: number; y: number; width: number; height: number }, additive: boolean): void;

  undo(): void;
  redo(): void;
  panByScreen(dx: number, dy: number): void;
  zoomBy(factor: number, anchor?: Point): void;
  fitToContent(bounds?: Rect): void;
  centerOnBlock(blockId: string): void;
  centerOnNet(netId: string): void;
  centerOnWorld(point: Point): void;

  runLayout(): Promise<void>;
  clearDiagram(): void;
  /** Replace all canvas content with an explicitly reviewed candidate. */
  replaceDiagram(doc: CanvasDoc, source: string, message: string): void;
  loadTemplate(): void;
  exportJson(): string;
}

function bootstrapDoc(design: string): { doc: CanvasDoc; source: string } {
  const graph = draftForDesign(design);
  const base = docFromLegacy(graph);
  if (graph.modules.length === 0) {
    return { doc: base, source: "empty" };
  }
  const plan = layeredLayout(base, null, LAYOUT_OPTIONS);
  return {
    doc: applyOps(base, moveBlocksOps(base, layoutMoves(plan))),
    source: "template",
  };
}

function messageOf(cause: unknown): string {
  return cause instanceof Error ? cause.message : String(cause);
}

/** 删除块时把后代一起带上，避免 parent_id 悬空导致下次加载整张被拒。 */
function withDescendants(doc: CanvasDoc, ids: readonly string[]): string[] {
  const result = new Set(ids);
  for (const block of Object.values(doc.blocks)) {
    const path = ancestorPath(doc, block.id);
    if (path.some((ancestor) => result.has(ancestor.id))) {
      result.add(block.id);
    }
  }
  return [...result];
}

function workerFactory(): WorkerPort | null {
  if (typeof Worker === "undefined") {
    return null;
  }
  // 浏览器 Worker 的 onmessage 参数比 WorkerPort 更宽，结构兼容但 TS 不自动接受。
  return new Worker(new URL("../../lib/blockdiagram/worker/canvas.worker.ts", import.meta.url), {
    type: "module",
  }) as unknown as WorkerPort;
}

export interface BlockEditorOptions {
  /** 测试注入：绕过 IndexedDB/localStorage。 */
  store?: DraftStore;
  /** 草稿读取超时（毫秒），超时后回退到模板并提示。 */
  loadTimeoutMs?: number;
  /** 服务端草稿宿主提供初始图和编辑回调；切换草稿时由宿主重新挂载。 */
  hosted?: { initialDoc: CanvasDoc; onChange?: (doc: CanvasDoc) => void };
}

export function useBlockEditor(initialDesign: DesignId, options: BlockEditorOptions = {}): BlockEditor {
  const hostedRef = useRef(options.hosted);
  hostedRef.current = options.hosted;
  const hosted = options.hosted !== undefined;
  const [boot] = useState(() => options.hosted
    ? { doc: options.hosted.initialDoc, source: "workspace draft" }
    : bootstrapDoc(initialDesign));
  const loadTimeoutMs = options.loadTimeoutMs ?? DRAFT_LOAD_TIMEOUT_MS;

  const [doc, setDocState] = useState<CanvasDoc>(boot.doc);
  const [design, setDesignState] = useState<DesignId>(initialDesign);
  const [scopeId, setScopeIdState] = useState<string | null>(null);
  const [selection, setSelectionState] = useState<Selection>(() => clearSelection());
  const [hover, setHoverState] = useState<HoverState>(() => emptyHover());
  const [viewport, setViewportState] = useState({ x: 48, y: 48, k: 1 });
  const [viewportSize, setViewportSizeState] = useState({ width: DEFAULT_SIZE.width, height: DEFAULT_SIZE.height });
  const [style, setStyleState] = useState<SymbolStyle>("schematic");
  const [showGrid, setShowGridState] = useState(true);
  const [showNetNames, setShowNetNamesState] = useState(true);
  const [issues, setIssues] = useState<CanvasIssue[]>([]);
  const [pending, setPendingState] = useState<PendingWire | null>(null);
  const [notice, setNoticeState] = useState<string | null>(null);
  const [saveState, setSaveState] = useState<SaveState>(hosted ? "saved" : "loading");
  const [saveError, setSaveError] = useState<string | null>(null);
  const [draftSource, setDraftSource] = useState(boot.source);
  const [layoutRunning, setLayoutRunning] = useState(false);
  const [history, setHistoryState] = useState<History>(() => createHistory());
  const [loaded, setLoaded] = useState(hosted);

  const docRef = useRef(doc);
  const designRef = useRef(design);
  const scopeRef = useRef<string | null>(null);
  const selectionRef = useRef(selection);
  const viewportRef = useRef(viewport);
  const pendingRef = useRef<PendingWire | null>(null);
  const historyRef = useRef(history);
  const indexRef = useRef<SceneIndex>(buildSceneIndex(doc, null));
  const clipboardRef = useRef<Clipboard | null>(null);
  const sizeRef = useRef({ width: DEFAULT_SIZE.width, height: DEFAULT_SIZE.height });
  const didFitRef = useRef(false);
  const saveTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const storeRef = useRef<DraftStore | null>(null);
  const runnerRef = useRef<TaskRunner | null>(null);

  const store = (): DraftStore => {
    storeRef.current ??= options.store ?? createDraftStore();
    return storeRef.current;
  };

  const runner = (): TaskRunner => {
    runnerRef.current ??= createWorkerTaskRunner(workerFactory);
    return runnerRef.current;
  };

  const commitDoc = useCallback((next: CanvasDoc, descriptor: string): void => {
    docRef.current = next;
    setDocState(next);
    setSaveState((state) => (state === "error" ? state : "dirty"));
    void descriptor;
  }, []);

  // 视口一旦变化必须同时写 ref 与 state：只写 state 会让下一次平移从旧视口起算。
  const setViewport = useCallback((next: Viewport): void => {
    viewportRef.current = next;
    setViewportState(next);
  }, []);

  const fitViewport = useCallback(
    (content: { x: number; y: number; width: number; height: number }): void => {
      setViewport(hostedRef.current ? fitTo(content, sizeRef.current, 24) : fitToReadable(content, sizeRef.current, 64));
    },
    [setViewport],
  );

  const scheduleSave = useCallback((): void => {
    if (hostedRef.current) {
      // 通知已完成的编辑；网络写入由统一草稿与 If-Match 处理。
      hostedRef.current.onChange?.(docRef.current);
      return;
    }
    if (saveTimerRef.current !== null) {
      clearTimeout(saveTimerRef.current);
    }
    saveTimerRef.current = setTimeout(() => {
      saveTimerRef.current = null;
      const target = docRef.current;
      const name = designRef.current;
      setSaveState("saving");
      store()
        .save(name, target)
        .then(() => {
          setSaveState("saved");
          setSaveError(null);
        })
        .catch((cause: unknown) => {
          setSaveState("error");
          setSaveError(`Draft could not be saved: ${messageOf(cause)}`);
        });
    }, SAVE_DEBOUNCE_MS);
  }, []);

  const dispatchOps = useCallback(
    (ops: readonly Op[], label: string, coalesce?: string): void => {
      if (ops.length === 0) {
        return;
      }
      const current = docRef.current;
      const next = applyOps(current, ops);
      syncSceneIndex(indexRef.current, next, ops, scopeRef.current);
      commitDoc(next, label);
      const merged = commit(historyRef.current, label, ops, coalesce === undefined ? {} : { key: coalesce });
      historyRef.current = merged;
      setHistoryState(merged);
      setSelectionState((current_) => pruneSelection(next, current_));
      scheduleSave();
    },
    [commitDoc, scheduleSave],
  );

  const replaceDoc = useCallback(
    (next: CanvasDoc, source: string, message: string | null): void => {
      docRef.current = next;
      setDocState(next);
      indexRef.current = buildSceneIndex(next, scopeRef.current);
      const fresh = createHistory();
      historyRef.current = fresh;
      setHistoryState(fresh);
      selectionRef.current = clearSelection();
      setSelectionState(selectionRef.current);
      pendingRef.current = null;
      setPendingState(null);
      setDraftSource(source);
      setNoticeState(message);
      fitViewport(blocksBounds(next, scopeRef.current));
      setSaveState("dirty");
      scheduleSave();
    },
    [fitViewport, scheduleSave],
  );

  // 首次挂载与切换设计时读草稿；没有草稿就用模板（已自动布局）。
  // 存储不回应（IndexedDB 被其他标签页阻塞）时按超时降级到模板，不把页面卡在 loading。
  useEffect(() => {
    if (hosted) return;
    let cancelled = false;
    let settled = false;
    setSaveState("loading");
    setLoaded(false);
    const finish = (): void => {
      settled = true;
      setLoaded(true);
    };
    const timer = setTimeout(() => {
      if (cancelled || settled) {
        return;
      }
      finish();
      setSaveState("saved");
      fitViewport(blocksBounds(docRef.current, null));
      setNotice(
        `Draft storage did not answer within ${Math.round(loadTimeoutMs / 1000)} s; showing the template. `
        + "Edits still save automatically once storage responds.",
      );
    }, loadTimeoutMs);
    store()
      .load(design)
      .then((result) => {
        if (cancelled) {
          return;
        }
        if (settled) {
          // 迟到结果：用户尚未编辑就换成真实草稿，避免自动保存把用户数据覆盖成模板。
          if (result.doc !== null && historyRef.current.past.length === 0) {
            replaceDoc(
              result.doc,
              result.migrated ? "migrated v1" : result.source,
              "The draft arrived after the timeout and was loaded instead of the template.",
            );
          }
          return;
        }
        if (result.doc !== null) {
          replaceDoc(
            result.doc,
            result.migrated ? "migrated v1" : result.source,
            result.migrated
              ? "Loaded and migrated the v1 draft. The original localStorage entry was left untouched."
              : null,
          );
        } else {
          setSaveState(result.error === null ? "saved" : "error");
          if (result.error !== null) {
            setSaveError(result.error);
          }
          fitViewport(blocksBounds(docRef.current, null));
        }
        finish();
      })
      .catch((cause: unknown) => {
        if (cancelled || settled) {
          return;
        }
        setSaveState("error");
        setSaveError(`Draft storage is unavailable: ${messageOf(cause)}`);
        finish();
      });
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
    // design 变化时重新加载；replaceDoc / fitViewport / store 是稳定引用。
  }, [design, fitViewport, hosted, loadTimeoutMs, replaceDoc]);

  // 草稿加载完成后首次适配一次；加载期间画布可能还没有尺寸。
  useEffect(() => {
    // Hosted diagrams must wait for the actual canvas dimensions from BlockCanvas.
    if (hosted || !loaded || didFitRef.current) {
      return;
    }
    didFitRef.current = true;
    fitViewport(blocksBounds(docRef.current, scopeRef.current));
  }, [fitViewport, hosted, loaded]);

  // 校验去抖：拖拽过程中不逐帧跑 lint。
  useEffect(() => {
    const timer = setTimeout(() => {
      setIssues(lintScope(doc, scopeId));
    }, LINT_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [doc, scopeId]);

  useEffect(() => {
    return () => {
      if (saveTimerRef.current !== null) {
        clearTimeout(saveTimerRef.current);
      }
      runnerRef.current?.dispose();
    };
  }, []);

  const issueCounts = useMemo(() => countIssues(issues), [issues]);
  const scopePath = useMemo(() => ancestorPath(doc, scopeId), [doc, scopeId]);
  const blocks = useMemo(() => listBlocks(doc, scopeId), [doc, scopeId]);
  const nets = useMemo(() => listNets(doc, scopeId), [doc, scopeId]);
  const selectedBlocks = useMemo(
    () => selection.blocks.flatMap((id) => (doc.blocks[id] === undefined ? [] : [doc.blocks[id] as CanvasBlock])),
    [doc, selection.blocks],
  );
  const selectedNet = selection.net === null ? null : doc.nets[selection.net] ?? null;
  const undoInfo = useMemo(() => historyState(history), [history]);

  const snapshot = useCallback(
    (): EditorSnapshot => ({ doc: docRef.current, scopeId: scopeRef.current, index: indexRef.current }),
    [],
  );

  const setSelection = useCallback((next: Selection): void => {
    selectionRef.current = next;
    setSelectionState(next);
  }, []);

  const setHover = useCallback((next: HoverState): void => {
    setHoverState(next);
  }, []);

  const setPending = useCallback((next: PendingWire | null): void => {
    pendingRef.current = next;
    setPendingState(next);
  }, []);

  const setNotice = useCallback((next: string | null): void => {
    setNoticeState(next);
  }, []);

  const setScope = useCallback(
    (next: string | null): void => {
      scopeRef.current = next;
      setScopeIdState(next);
      indexRef.current = buildSceneIndex(docRef.current, next);
      selectionRef.current = clearSelection();
      setSelectionState(selectionRef.current);
      pendingRef.current = null;
      setPendingState(null);
      setHoverState(emptyHover());
      fitViewport(blocksBounds(docRef.current, next));
    },
    [fitViewport],
  );

  const setDesign = useCallback(
    (next: DesignId) => {
      if (hostedRef.current || next === designRef.current) {
        return;
      }
      designRef.current = next;
      setDesignState(next);
      didFitRef.current = false;
      scopeRef.current = null;
      setScopeIdState(null);
    },
    [],
  );

  const setStyle = useCallback((next: SymbolStyle) => setStyleState(next), []);
  const setShowGrid = useCallback((next: boolean) => setShowGridState(next), []);
  const setShowNetNames = useCallback((next: boolean) => setShowNetNamesState(next), []);

  const setViewportSize = useCallback((width: number, height: number): void => {
    if (width <= 0 || height <= 0) return;
    sizeRef.current = { width, height };
    setViewportSizeState({ width, height });
    if (!didFitRef.current) {
      didFitRef.current = true;
      fitViewport(blocksBounds(docRef.current, scopeRef.current));
    }
  }, [fitViewport]);

  const dismissNotice = useCallback(() => setNotice(null), []);

  const placeBlock = useCallback(
    (kind: ModuleKind, at: Point, ioDirection?: PortDirection): void => {
      // 传入的是“放置点”；块以该点为视觉中心，纵向略偏上，与拖拽手感一致。
      const snapped = snapPoint({ x: at.x - BLOCK_WIDTH / 2, y: at.y - 32 });
      const result = addBlockOps(docRef.current, scopeRef.current, kind, snapped, {
        ...(ioDirection === undefined ? {} : { ioDirection }),
        ...(kind === "memory" || kind === "fifo" ? { depth: 16 } : {}),
      });
      if (result.error !== null) {
        setNotice(result.error);
        return;
      }
      dispatchOps(result.ops, `Add ${kind}`);
      if (result.block !== null) {
        setSelection(selectOnlyBlock(result.block.id));
      }
      setNotice(null);
    },
    [dispatchOps, setNotice, setSelection],
  );

  const addBlock = useCallback(
    (kind: ModuleKind, ioDirection?: PortDirection): void => {
      const center = viewportCenter(viewportRef.current, sizeRef.current);
      placeBlock(kind, center, ioDirection);
    },
    [placeBlock],
  );

  const addBlockAt = useCallback(
    (kind: ModuleKind, at: Point, ioDirection?: PortDirection): void => {
      placeBlock(kind, at, ioDirection);
    },
    [placeBlock],
  );

  const patchBlock = useCallback(
    (blockId: string, patch: BlockPatch, coalesce?: string): void => {
      const ops = patchBlockOps(docRef.current, blockId, patch);
      dispatchOps(ops, "Edit block", coalesce === undefined ? undefined : `block:${blockId}:${coalesce}`);
    },
    [dispatchOps],
  );

  const addPort = useCallback(
    (blockId: string, port: { name: string; direction: PortDirection; width: number }): string | null => {
      const result = addPortOps(docRef.current, blockId, port);
      if (result.error !== null) {
        return result.error;
      }
      dispatchOps(result.ops, "Add port");
      return null;
    },
    [dispatchOps],
  );

  const removePort = useCallback(
    (blockId: string, portId: string): void => {
      dispatchOps(removePortOps(docRef.current, blockId, portId), "Remove port");
    },
    [dispatchOps],
  );

  const removeNet = useCallback(
    (netId: string): void => {
      dispatchOps(deleteNetOps(docRef.current, netId), "Remove net");
    },
    [dispatchOps],
  );

  const toggleCollapsed = useCallback(
    (blockId: string): void => {
      dispatchOps(toggleCollapsedOps(docRef.current, blockId), "Toggle subgraph");
    },
    [dispatchOps],
  );

  const deleteSelection = useCallback((): void => {
    const current = selectionRef.current;
    if (current.net !== null) {
      dispatchOps(deleteNetOps(docRef.current, current.net), "Remove net");
      setSelection(clearSelection());
      return;
    }
    if (current.blocks.length === 0) {
      return;
    }
    const ids = withDescendants(docRef.current, current.blocks);
    dispatchOps(deleteBlocksOps(docRef.current, ids), "Delete blocks");
    setSelection(clearSelection());
    if (scopeRef.current !== null && !docRef.current.blocks[scopeRef.current]) {
      setScope(null);
    }
  }, [dispatchOps, setScope, setSelection]);

  const copySelection = useCallback((): void => {
    const current = selectionRef.current;
    if (current.blocks.length === 0) {
      return;
    }
    clipboardRef.current = copyBlocks(docRef.current, current.blocks);
    setNotice(`Copied ${current.blocks.length} block(s).`);
  }, [setNotice]);

  const paste = useCallback((): void => {
    const clipboard = clipboardRef.current;
    if (clipboard === null) {
      return;
    }
    const result = pasteClipboard(docRef.current, scopeRef.current, clipboard);
    if (result.error !== null) {
      setNotice(result.error);
      return;
    }
    dispatchOps(result.ops, "Paste");
    if (result.blockIds.length > 0) {
      setSelection(selectBlockIds(clearSelection(), result.blockIds));
    }
  }, [dispatchOps, setNotice, setSelection]);

  const duplicateSelection = useCallback((): void => {
    const current = selectionRef.current;
    if (current.blocks.length === 0) {
      return;
    }
    const result = duplicateBlocks(docRef.current, scopeRef.current, current.blocks);
    if (result.error !== null) {
      setNotice(result.error);
      return;
    }
    dispatchOps(result.ops, "Duplicate");
    if (result.blockIds.length > 0) {
      setSelection(selectBlockIds(clearSelection(), result.blockIds));
    }
  }, [dispatchOps, setNotice, setSelection]);

  const selectAll = useCallback((): void => {
    const ids = listBlocks(docRef.current, scopeRef.current).map((block) => block.id);
    setSelection(selectBlockIds(clearSelection(), ids));
  }, [setSelection]);

  const clickPort = useCallback(
    (hit: PortHit): void => {
      const current = pendingRef.current;
      if (current === null) {
        if (hit.direction === "output") {
          setPending({ block: hit.block, port: hit.port, direction: hit.direction });
          setNotice("Pick an input port to finish the wire (Esc cancels).");
        } else {
          setNotice("Start a wire from an output port, then click an input port.");
        }
        return;
      }
      if (hit.block === current.block && hit.port === current.port) {
        setPending(null);
        setNotice(null);
        return;
      }
      if (hit.direction === "output") {
        setPending({ block: hit.block, port: hit.port, direction: hit.direction });
        return;
      }
      const result = connectOps(
        docRef.current,
        scopeRef.current,
        { block: current.block, port: current.port },
        { block: hit.block, port: hit.port },
      );
      if (result.error !== null) {
        setNotice(result.error);
        return;
      }
      dispatchOps(result.ops, "Connect");
      setPending(null);
      setNotice(result.widthMismatch ? "Connected, but the port widths differ (see issues)." : null);
    },
    [dispatchOps, setNotice, setPending],
  );

  const cancelPending = useCallback((): void => {
    if (pendingRef.current !== null) {
      setPending(null);
      setNotice(null);
    }
  }, [setNotice, setPending]);

  const moveLive = useCallback(
    (moves: ReadonlyArray<{ block_id: string; x: number; y: number }>): void => {
      const ops = moveBlocksOps(docRef.current, snapMoves(moves, GRID_STEP));
      if (ops.length === 0) {
        return;
      }
      const next = applyOps(docRef.current, ops);
      syncSceneIndex(indexRef.current, next, ops, scopeRef.current);
      commitDoc(next, "Move blocks");
    },
    [commitDoc],
  );

  const commitMove = useCallback(
    (origins: ReadonlyArray<{ block_id: string; x: number; y: number }>): void => {
      const moves: Array<{ block_id: string; before: Point; after: Point }> = [];
      for (const origin of origins) {
        const block = docRef.current.blocks[origin.block_id];
        if (block === undefined) {
          continue;
        }
        if (block.x === origin.x && block.y === origin.y) {
          continue;
        }
        moves.push({
          block_id: origin.block_id,
          before: { x: origin.x, y: origin.y },
          after: { x: block.x, y: block.y },
        });
      }
      if (moves.length === 0) {
        return;
      }
      const merged = commit(historyRef.current, "Move blocks", [{ type: "move_blocks", moves }]);
      historyRef.current = merged;
      setHistoryState(merged);
      scheduleSave();
    },
    [scheduleSave],
  );

  const selectInRect = useCallback(
    (rect: { x: number; y: number; width: number; height: number }, additive: boolean): void => {
      const hits: string[] = [];
      indexRef.current.blocks.queryRect(rect).forEach((entry) => hits.push(entry.id));
      const ordered = listBlocks(docRef.current, scopeRef.current)
        .map((block) => block.id)
        .filter((id) => hits.includes(id));
      if (ordered.length === 0 && !additive) {
        setSelection(clearSelection());
        return;
      }
      const base = additive ? selectionRef.current : clearSelection();
      setSelection(selectBlockIds(base, ordered, additive));
    },
    [setSelection],
  );

  const undo = useCallback((): void => {
    const history = historyRef.current;
    const entry = history.past[history.past.length - 1];
    const result = applyUndo(docRef.current, history);
    if (entry === undefined || result === null) {
      return;
    }
    syncSceneIndex(indexRef.current, result.doc, entry.inverse, scopeRef.current);
    docRef.current = result.doc;
    setDocState(result.doc);
    historyRef.current = result.history;
    setHistoryState(result.history);
    setSelection(pruneSelection(result.doc, selectionRef.current));
    setSaveState("dirty");
    scheduleSave();
    setNotice(`Undo: ${result.label}`);
  }, [scheduleSave, setNotice]);

  const redo = useCallback((): void => {
    const history = historyRef.current;
    const entry = history.future[0];
    const result = applyRedo(docRef.current, history);
    if (entry === undefined || result === null) {
      return;
    }
    syncSceneIndex(indexRef.current, result.doc, entry.ops, scopeRef.current);
    docRef.current = result.doc;
    setDocState(result.doc);
    historyRef.current = result.history;
    setHistoryState(result.history);
    setSelection(pruneSelection(result.doc, selectionRef.current));
    setSaveState("dirty");
    scheduleSave();
    setNotice(`Redo: ${result.label}`);
  }, [scheduleSave, setNotice]);

  const panByScreen = useCallback(
    (dx: number, dy: number): void => {
      setViewport(panBy(viewportRef.current, dx, dy));
    },
    [setViewport],
  );

  const zoomBy = useCallback(
    (factor: number, anchor?: Point): void => {
      const base = viewportRef.current;
      const target = anchor ?? { x: sizeRef.current.width / 2, y: sizeRef.current.height / 2 };
      setViewport(zoomAt(base, target, factor));
    },
    [setViewport],
  );

  const fitToContent = useCallback((bounds?: Rect): void => {
    setViewport(fitTo(bounds ?? blocksBounds(docRef.current, scopeRef.current), sizeRef.current, 24));
  }, [setViewport]);

  const centerOnBlock = useCallback(
    (blockId: string): void => {
      const block = docRef.current.blocks[blockId];
      if (block === undefined) {
        return;
      }
      const k = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, Math.max(viewportRef.current.k, 0.8)));
      setViewport({
        k,
        x: sizeRef.current.width / 2 - (block.x + BLOCK_WIDTH / 2) * k,
        y: sizeRef.current.height / 2 - (block.y + blockHeight(block) / 2) * k,
      });
    },
    [setViewport],
  );

  const centerOnWorld = useCallback(
    (point: Point): void => {
      const k = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, viewportRef.current.k));
      setViewport({
        k,
        x: sizeRef.current.width / 2 - point.x * k,
        y: sizeRef.current.height / 2 - point.y * k,
      });
    },
    [setViewport],
  );

  /** 连线中点：以两端块的中心平均，不依赖具体路由形状。 */
  const centerOnNet = useCallback(
    (netId: string): void => {
      const net = docRef.current.nets[netId];
      if (net === undefined) {
        return;
      }
      const from = docRef.current.blocks[net.from.block];
      const to = docRef.current.blocks[net.to.block];
      if (from === undefined || to === undefined) {
        return;
      }
      centerOnWorld({
        x: (from.x + BLOCK_WIDTH / 2 + to.x + BLOCK_WIDTH / 2) / 2,
        y: (from.y + blockHeight(from) / 2 + to.y + blockHeight(to) / 2) / 2,
      });
    },
    [centerOnWorld],
  );

  const runLayout = useCallback(async (): Promise<void> => {
    setLayoutRunning(true);
    try {
      const plan = await runner().run("layout", {
        doc: docRef.current,
        scopeId: scopeRef.current,
        options: LAYOUT_OPTIONS,
      });
      const ops = moveBlocksOps(docRef.current, layoutMoves(plan));
      dispatchOps(ops, "Auto layout");
      // 按布局后的真实块包围盒适配，而不是计划的画布尺寸；否则下方会留大片空白。
      const nextDoc = applyOps(docRef.current, ops);
      fitViewport(blocksBounds(nextDoc, scopeRef.current));
      setNotice(
        plan.cycles.length > 0
          ? `Layout applied; ${plan.cycles.length} block(s) sit in a cycle and were placed by relaxation.`
          : `Layout applied to ${Object.keys(plan.positions).length} block(s).`,
      );
    } catch (cause) {
      setNotice(`Layout failed: ${messageOf(cause)}`);
    } finally {
      setLayoutRunning(false);
    }
  }, [dispatchOps, fitViewport, setNotice]);

  const clearDiagram = useCallback((): void => {
    const ids = Object.keys(docRef.current.blocks);
    if (ids.length === 0) {
      return;
    }
    dispatchOps(deleteBlocksOps(docRef.current, ids), "Clear diagram");
    setSelection(clearSelection());
    setScope(null);
    setNotice("Diagram cleared in this browser. Undo still restores it.");
  }, [dispatchOps, setScope, setSelection, setNotice]);

  const loadTemplate = useCallback((): void => {
    const next = bootstrapDoc(designRef.current).doc;
    replaceDoc(next, "template", "Template loaded. It is not model output and not parsed from a run.");
    setScope(null);
  }, [replaceDoc, setScope]);

  const replaceDiagram = useCallback((next: CanvasDoc, source: string, message: string): void => {
    replaceDoc(next, source, message);
    setScope(null);
  }, [replaceDoc, setScope]);

  const exportJson = useCallback((): string => exportDoc(docRef.current), []);

  // 文档被替换（加载草稿/模板）后重新校验。
  useEffect(() => {
    setIssues(lintScope(doc, scopeId));
  }, [doc, scopeId]);

  // 删除当前 scope 的 owner 时退回根图。
  useEffect(() => {
    if (scopeId !== null && doc.blocks[scopeId] === undefined) {
      setScope(null);
    }
  }, [doc, scopeId, setScope]);

  const zoomPct = zoomPercent(viewport);
  const canUndoNow = canUndo(history);
  const canRedoNow = canRedo(history);

  return useMemo<BlockEditor>(
    () => ({
      doc,
      design,
      scopeId,
      scopePath,
      selection,
      hover,
      viewport,
      viewportSize,
      zoomPercent: zoomPct,
      style,
      showGrid,
      showNetNames,
      issues,
      issueCounts,
      pending,
      notice,
      saveState,
      saveError,
      draftSource,
      layoutRunning,
      undoLabel: undoInfo.undoLabel,
      redoLabel: undoInfo.redoLabel,
      canUndo: canUndoNow,
      canRedo: canRedoNow,
      blocks,
      nets,
      selectedBlocks,
      selectedNet,
      index: indexRef.current,
      snapshot,

      setDesign,
      setScope,
      setSelection,
      setHover,
      setStyle,
      setShowGrid,
      setShowNetNames,
      setViewportSize,
      dismissNotice,

      addBlock,
      addBlockAt,
      patchBlock,
      addPort,
      removePort,
      removeNet,
      toggleCollapsed,
      deleteSelection,
      copySelection,
      paste,
      duplicateSelection,
      selectAll,

      clickPort,
      cancelPending,
      moveLive,
      commitMove,
      selectInRect,

      undo,
      redo,
      panByScreen,
      zoomBy,
      fitToContent,
      centerOnBlock,
      centerOnNet,
      centerOnWorld,

      runLayout,
      clearDiagram,
      replaceDiagram,
      loadTemplate,
      exportJson,
    }),
    [
      doc,
      design,
      scopeId,
      scopePath,
      selection,
      hover,
      viewport,
      viewportSize,
      zoomPct,
      style,
      showGrid,
      showNetNames,
      issues,
      issueCounts,
      pending,
      notice,
      saveState,
      saveError,
      draftSource,
      layoutRunning,
      undoInfo.undoLabel,
      undoInfo.redoLabel,
      canUndoNow,
      canRedoNow,
      blocks,
      nets,
      selectedBlocks,
      selectedNet,
      snapshot,
      setDesign,
      setScope,
      setSelection,
      setHover,
      setStyle,
      setShowGrid,
      setShowNetNames,
      setViewportSize,
      dismissNotice,
      addBlock,
      addBlockAt,
      patchBlock,
      addPort,
      removePort,
      removeNet,
      toggleCollapsed,
      deleteSelection,
      copySelection,
      paste,
      duplicateSelection,
      selectAll,
      clickPort,
      cancelPending,
      moveLive,
      commitMove,
      selectInRect,
      undo,
      redo,
      panByScreen,
      zoomBy,
      fitToContent,
      centerOnBlock,
      centerOnNet,
      centerOnWorld,
      runLayout,
      clearDiagram,
      replaceDiagram,
      loadTemplate,
      exportJson,
    ],
  );
}
