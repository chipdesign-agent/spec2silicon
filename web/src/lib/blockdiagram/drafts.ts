/**
 * 草稿持久化：IndexedDB 优先，localStorage 降级。
 *
 * - 键按设计名区分，写入带版本号与时间戳。
 * - 旧 schema:1 草稿（localStorage）首次打开时只读迁移；迁移失败保留原键并返回错误，
 *   绝不清空用户数据。
 * - IndexedDB 存在但写入失败时把错误抛给调用方（状态栏常驻警告），
 *   不静默改道到 localStorage——否则用户以为已保存。
 */
import {
  describeRawDraft,
  docFromLegacy,
  loadDesignGraph,
  parseDoc,
} from "./doc";
import type { CanvasDoc } from "./types";

export const DRAFT_DB_NAME = "cda-rtl-canvas";
export const DRAFT_STORE_NAME = "drafts";
export const DRAFT_ENVELOPE_VERSION = 2;
export const LEGACY_KEY_PREFIX = "cda.rtlCanvas.v1.";
export const DRAFT_KEY_PREFIX = "cda.rtlCanvas.v2.";

export type DraftBackendKind = "indexeddb" | "localstorage" | "memory";

export interface DraftBackend {
  readonly kind: DraftBackendKind;
  get(design: string): Promise<string | null>;
  put(design: string, payload: string): Promise<void>;
  remove(design: string): Promise<void>;
}

export interface DraftLoadResult {
  doc: CanvasDoc | null;
  /** 数据来自哪里；none 表示没有草稿。 */
  source: DraftBackendKind | "legacy" | "none";
  migrated: boolean;
  error: string | null;
}

export interface DraftStore {
  readonly kind: DraftBackendKind;
  load(design: string): Promise<DraftLoadResult>;
  save(design: string, doc: CanvasDoc): Promise<void>;
  clear(design: string): Promise<void>;
}

interface DraftEnvelope {
  v: number;
  saved_at: number;
  doc: CanvasDoc;
}

function messageOf(cause: unknown): string {
  return cause instanceof Error ? cause.message : String(cause);
}

function readEnvelope(raw: string): CanvasDoc | null {
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw) as unknown;
  } catch {
    return null;
  }
  if (typeof parsed === "object" && parsed !== null && !Array.isArray(parsed)) {
    const envelope = parsed as Partial<DraftEnvelope>;
    if (envelope.doc !== undefined) {
      const doc = parseDoc(envelope.doc);
      if (doc !== null) {
        return doc;
      }
    }
  }
  // 兼容"直接存文档"的写入方。
  return parseDoc(parsed);
}

export function createLocalStorageBackend(storage: Storage): DraftBackend {
  return {
    kind: "localstorage",
    async get(design) {
      return storage.getItem(`${DRAFT_KEY_PREFIX}${design}`);
    },
    async put(design, payload) {
      storage.setItem(`${DRAFT_KEY_PREFIX}${design}`, payload);
    },
    async remove(design) {
      storage.removeItem(`${DRAFT_KEY_PREFIX}${design}`);
    },
  };
}

export function createMemoryBackend(initial: Record<string, string> = {}): DraftBackend {
  const data = new Map<string, string>(Object.entries(initial));
  return {
    kind: "memory",
    async get(design) {
      return data.get(design) ?? null;
    },
    async put(design, payload) {
      data.set(design, payload);
    },
    async remove(design) {
      data.delete(design);
    },
  };
}

function openDatabase(factory: IDBFactory): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const request = factory.open(DRAFT_DB_NAME, 1);
    request.onupgradeneeded = () => {
      const db = request.result;
      if (!db.objectStoreNames.contains(DRAFT_STORE_NAME)) {
        db.createObjectStore(DRAFT_STORE_NAME);
      }
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error ?? new Error("IndexedDB could not be opened."));
    request.onblocked = () => reject(new Error("IndexedDB upgrade is blocked by another tab."));
  });
}

export function createIndexedDbBackend(factory: IDBFactory): DraftBackend {
  let database: Promise<IDBDatabase> | null = null;
  const db = () => {
    database ??= openDatabase(factory);
    return database;
  };
  return {
    kind: "indexeddb",
    async get(design) {
      const handle = await db();
      return new Promise<string | null>((resolve, reject) => {
        const tx = handle.transaction(DRAFT_STORE_NAME, "readonly");
        const request = tx.objectStore(DRAFT_STORE_NAME).get(design);
        request.onsuccess = () => {
          const value: unknown = request.result;
          resolve(typeof value === "string" ? value : null);
        };
        request.onerror = () => reject(request.error ?? new Error("IndexedDB read failed."));
      });
    },
    async put(design, payload) {
      const handle = await db();
      await new Promise<void>((resolve, reject) => {
        const tx = handle.transaction(DRAFT_STORE_NAME, "readwrite");
        tx.objectStore(DRAFT_STORE_NAME).put(payload, design);
        tx.oncomplete = () => resolve();
        tx.onerror = () => reject(tx.error ?? new Error("IndexedDB write failed."));
        tx.onabort = () => reject(tx.error ?? new Error("IndexedDB write was aborted."));
      });
    },
    async remove(design) {
      const handle = await db();
      await new Promise<void>((resolve, reject) => {
        const tx = handle.transaction(DRAFT_STORE_NAME, "readwrite");
        tx.objectStore(DRAFT_STORE_NAME).delete(design);
        tx.oncomplete = () => resolve();
        tx.onerror = () => reject(tx.error ?? new Error("IndexedDB delete failed."));
      });
    },
  };
}

export function encodeDraft(doc: CanvasDoc, now: number = Date.now()): string {
  const envelope: DraftEnvelope = { v: DRAFT_ENVELOPE_VERSION, saved_at: now, doc };
  return JSON.stringify(envelope);
}

export function createDraftStore(
  backend?: DraftBackend,
  storage?: Storage | null,
): DraftStore {
  const resolved =
    backend
    ?? (typeof indexedDB !== "undefined"
      ? createIndexedDbBackend(indexedDB)
      : typeof window !== "undefined" && window.localStorage
        ? createLocalStorageBackend(window.localStorage)
        : createMemoryBackend());
  const legacyStorage =
    storage === undefined ? (typeof window === "undefined" ? null : window.localStorage) : storage;

  return {
    kind: resolved.kind,
    async load(design) {
      let raw: string | null = null;
      try {
        raw = await resolved.get(design);
      } catch (cause) {
        return {
          doc: null,
          source: resolved.kind,
          migrated: false,
          error: `Draft storage is unavailable: ${messageOf(cause)}`,
        };
      }
      if (raw !== null) {
        const doc = readEnvelope(raw);
        if (doc === null) {
          return {
            doc: null,
            source: resolved.kind,
            migrated: false,
            error:
              `The stored draft could not be read (${describeRawDraft(safeParse(raw))}). `
              + "It was left untouched.",
          };
        }
        return { doc, source: resolved.kind, migrated: false, error: null };
      }
      if (legacyStorage !== null) {
        const legacyRaw = legacyStorage.getItem(`${LEGACY_KEY_PREFIX}${design}`);
        if (legacyRaw !== null) {
          const legacy = loadDesignGraph(safeParse(legacyRaw), design);
          if (legacy === null) {
            return {
              doc: null,
              source: "legacy",
              migrated: false,
              error:
                `The v1 draft (${describeRawDraft(safeParse(legacyRaw))}) could not be migrated. `
                + "The original localStorage entry was left untouched.",
            };
          }
          return { doc: docFromLegacy(legacy), source: "legacy", migrated: true, error: null };
        }
      }
      return { doc: null, source: "none", migrated: false, error: null };
    },
    async save(design, doc) {
      await resolved.put(design, encodeDraft(doc));
    },
    async clear(design) {
      await resolved.remove(design);
    },
  };
}

function safeParse(raw: string): unknown {
  try {
    return JSON.parse(raw) as unknown;
  } catch {
    return null;
  }
}
