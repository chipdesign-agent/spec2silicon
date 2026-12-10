/**
 * 草稿持久化契约：IndexedDB 优先、旧 localStorage 只读迁移、迁移失败保留原数据、
 * 写入失败必须抛给调用方（状态栏常驻警告的来源）。
 */
import { describe, expect, it } from "vitest";

import { fifoStarterDesign } from "../rtlDesign";
import { docFromLegacy, emptyDoc, parseDoc } from "./doc";
import {
  DRAFT_KEY_PREFIX,
  LEGACY_KEY_PREFIX,
  createDraftStore,
  createLocalStorageBackend,
  createMemoryBackend,
  encodeDraft,
  type DraftBackend,
} from "./drafts";

const LEGACY_KEY = `${LEGACY_KEY_PREFIX}fifo`;

describe("draft store", () => {
  it("round-trips a saved document through the envelope", async () => {
    const backend = createMemoryBackend();
    const store = createDraftStore(backend, null);
    const doc = docFromLegacy(fifoStarterDesign());
    await store.save("fifo", doc);
    const loaded = await store.load("fifo");
    expect(loaded.error).toBeNull();
    expect(loaded.source).toBe("memory");
    expect(loaded.migrated).toBe(false);
    expect(loaded.doc).toEqual(doc);
  });

  it("migrates a v1 localStorage draft without touching the original key", async () => {
    const legacy = fifoStarterDesign();
    window.localStorage.setItem(LEGACY_KEY, JSON.stringify(legacy));
    const store = createDraftStore(createMemoryBackend(), window.localStorage);
    const loaded = await store.load("fifo");
    expect(loaded.source).toBe("legacy");
    expect(loaded.migrated).toBe(true);
    expect(loaded.doc?.schema).toBe(2);
    expect(Object.keys(loaded.doc?.blocks ?? {})).toHaveLength(legacy.modules.length);
    expect(window.localStorage.getItem(LEGACY_KEY)).not.toBeNull();
    expect(await store.load("fifo")).toMatchObject({ source: "legacy", migrated: true });
  });

  it("keeps an unreadable v1 draft and reports what it was", async () => {
    window.localStorage.setItem(LEGACY_KEY, "{not json");
    const store = createDraftStore(createMemoryBackend(), window.localStorage);
    const loaded = await store.load("fifo");
    expect(loaded.doc).toBeNull();
    expect(loaded.migrated).toBe(false);
    expect(loaded.error).toContain("could not be migrated");
    expect(loaded.error).toContain("left untouched");
    expect(window.localStorage.getItem(LEGACY_KEY)).toBe("{not json");
  });

  it("keeps an unreadable v2 draft and reports it", async () => {
    const backend = createMemoryBackend({ fifo: "garbage" });
    const store = createDraftStore(backend, null);
    const loaded = await store.load("fifo");
    expect(loaded.doc).toBeNull();
    expect(loaded.error).toContain("could not be read");
    expect(loaded.error).toContain("left untouched");
  });

  it("prefers the v2 draft over the legacy one", async () => {
    const doc = emptyDoc("fifo");
    window.localStorage.setItem(LEGACY_KEY, JSON.stringify(fifoStarterDesign()));
    const backend = createMemoryBackend({ fifo: encodeDraft(doc) });
    const store = createDraftStore(backend, window.localStorage);
    const loaded = await store.load("fifo");
    expect(loaded.source).toBe("memory");
    expect(loaded.migrated).toBe(false);
    expect(loaded.doc).toEqual(doc);
  });

  it("surfaces a write failure instead of silently falling back", async () => {
    const broken: DraftBackend = {
      kind: "indexeddb",
      async get() {
        return null;
      },
      async list() {
        return [];
      },
      async put() {
        throw new Error("disk full");
      },
      async remove() {
        return undefined;
      },
    };
    const store = createDraftStore(broken, null);
    await expect(store.save("fifo", emptyDoc("fifo"))).rejects.toThrow("disk full");
  });

  it("reports unreadable storage as an error without dropping data", async () => {
    const broken: DraftBackend = {
      kind: "indexeddb",
      async get() {
        throw new Error("blocked");
      },
      async list() {
        return [];
      },
      async put() {
        return undefined;
      },
      async remove() {
        return undefined;
      },
    };
    const store = createDraftStore(broken, null);
    const loaded = await store.load("fifo");
    expect(loaded.doc).toBeNull();
    expect(loaded.error).toContain("Draft storage is unavailable");
  });
});

describe("draft enumeration", () => {
  it("lists envelopes, direct documents and unreadable entries without changing originals", async () => {
    const fifo = emptyDoc("fifo");
    const uart = emptyDoc("uart");
    const backend = createMemoryBackend({
      fifo: encodeDraft(fifo, 123),
      uart: JSON.stringify(uart),
      broken: "{not json",
    });
    const store = createDraftStore(backend, null);
    const entries = await store.list();
    expect(entries.map((entry) => entry.design)).toEqual(["broken", "fifo", "uart"]);
    expect(entries[0]).toMatchObject({ source: "memory", doc: null, saved_at: null });
    expect(entries[0]?.error).toContain("left untouched");
    expect(entries[1]).toEqual({ design: "fifo", source: "memory", saved_at: 123, doc: fifo, error: null });
    expect(entries[2]).toEqual({ design: "uart", source: "memory", saved_at: null, doc: uart, error: null });
    expect(await backend.get("broken")).toBe("{not json");
  });

  it("prefers the primary backend and deduplicates localStorage and legacy fallbacks", async () => {
    const primary = emptyDoc("fifo");
    const fallback = emptyDoc("spi");
    const legacy = fifoStarterDesign();
    window.localStorage.setItem(`${DRAFT_KEY_PREFIX}fifo`, encodeDraft(emptyDoc("fifo"), 999));
    window.localStorage.setItem(`${LEGACY_KEY_PREFIX}fifo`, JSON.stringify(legacy));
    window.localStorage.setItem(`${DRAFT_KEY_PREFIX}spi`, encodeDraft(fallback, 456));
    window.localStorage.setItem(`${LEGACY_KEY_PREFIX}uart`, JSON.stringify({ ...legacy, design: "uart" }));
    window.localStorage.setItem("unrelated", "keep me");
    const store = createDraftStore(createMemoryBackend({ fifo: encodeDraft(primary, 123) }), window.localStorage);
    const entries = await store.list();
    expect(entries.map(({ design, source }) => ({ design, source }))).toEqual([
      { design: "fifo", source: "memory" },
      { design: "spi", source: "localstorage" },
      { design: "uart", source: "legacy" },
    ]);
    expect(entries[0]?.doc).toEqual(primary);
    expect(entries[0]?.saved_at).toBe(123);
    expect(entries[1]?.doc).toEqual(fallback);
    expect(entries[2]?.doc?.design).toBe("uart");
    expect(window.localStorage.getItem(`${DRAFT_KEY_PREFIX}fifo`)).toContain("999");
    expect(window.localStorage.getItem(LEGACY_KEY)).not.toBeNull();
    expect(window.localStorage.getItem("unrelated")).toBe("keep me");
  });

  it("surfaces enumeration failures instead of presenting an empty list", async () => {
    const broken: DraftBackend = {
      kind: "indexeddb",
      async get() { return null; },
      async list() { throw new Error("enumeration blocked"); },
      async put() { return undefined; },
      async remove() { return undefined; },
    };
    await expect(createDraftStore(broken, null).list()).rejects.toThrow("enumeration blocked");
  });
});

describe("localStorage backend", () => {
  it("namespaces keys by design and version", async () => {
    const backend = createLocalStorageBackend(window.localStorage);
    const doc = emptyDoc("uart");
    const payload = encodeDraft(doc, 123);
    await backend.put("uart", payload);
    expect(window.localStorage.getItem("cda.rtlCanvas.v2.uart")).toBe(payload);
    expect(await backend.get("uart")).toBe(payload);
    expect(parseDoc(JSON.parse(payload).doc)).toEqual(doc);
    window.localStorage.setItem(LEGACY_KEY, JSON.stringify(fifoStarterDesign()));
    window.localStorage.setItem("unrelated", "keep");
    expect((await backend.list()).map((entry) => entry.design)).toEqual(["uart"]);
    expect(window.localStorage.getItem(LEGACY_KEY)).not.toBeNull();
    await backend.remove("uart");
    expect(await backend.get("uart")).toBeNull();
  });
});
