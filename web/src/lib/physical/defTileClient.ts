import type { DefTileLod, DefTileResult } from "./defTiles";
import type { PhysicalBBox, PhysicalDesign } from "./model";

export interface DefIndexProgress {
  stage: "parse" | "index";
  percent: number;
  parsedShapes?: number;
}

export interface DefIndexSummary {
  design: PhysicalDesign;
  parsedShapes: number;
  vertices: number;
  incomplete: boolean;
  elapsedMs: number;
}

export interface DefTileQueryResult extends DefTileResult {}

type WorkerResponse = {
  id: number;
  type: "progress" | "indexed" | "tile" | "error";
  stage?: "parse" | "index";
  percent?: number;
  parsedShapes?: number;
  vertices?: number;
  incomplete?: boolean;
  elapsedMs?: number;
  design?: PhysicalDesign;
  shapes?: DefTileResult["shapes"];
  tiles?: number;
  lod?: DefTileLod;
  candidates?: number;
  truncated?: boolean;
  error?: string;
};

interface Pending {
  resolve: (response: WorkerResponse) => void;
  reject: (error: Error) => void;
  progress?: (progress: DefIndexProgress) => void;
  signal?: AbortSignal;
  abort?: () => void;
}

/** Long-lived DEF worker. It owns the full parsed index; only requested viewport tiles cross to React. */
export class DefTileWorkerClient {
  private readonly worker: Worker;
  private sequence = 0;
  private readonly pending = new Map<number, Pending>();
  private closed = false;

  constructor(worker = new Worker(new URL("./def.worker.ts", import.meta.url), { type: "module" })) {
    this.worker = worker;
    worker.onmessage = ({ data }: MessageEvent<WorkerResponse>) => this.receive(data);
    worker.onerror = (event) => this.failAll(new Error(event.message || "DEF worker failed"));
    worker.onmessageerror = () => this.failAll(new Error("Cannot deserialize DEF tile response"));
  }

  index(bytes: Uint8Array, signal?: AbortSignal, progress?: (value: DefIndexProgress) => void): Promise<DefIndexSummary> {
    const buffer = bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength);
    return this.request<DefIndexSummary>({ type: "index", bytes: buffer }, signal, progress, [buffer], (response) => {
      if (!response.design || response.parsedShapes === undefined || response.vertices === undefined
          || response.incomplete === undefined || response.elapsedMs === undefined) {
        throw new Error("Incomplete DEF index response");
      }
      return {
        design: response.design,
        parsedShapes: response.parsedShapes,
        vertices: response.vertices,
        incomplete: response.incomplete,
        elapsedMs: response.elapsedMs,
      };
    });
  }

  query(region: PhysicalBBox, visibleLayers: readonly string[] | ReadonlySet<string> | null, signal?: AbortSignal): Promise<DefTileQueryResult> {
    return this.request<DefTileQueryResult>({
      type: "query",
      region,
      visibleLayers: visibleLayers === null ? null : [...visibleLayers],
    }, signal, undefined, undefined, (response) => {
      if (!response.shapes || response.tiles === undefined || !response.lod
          || response.candidates === undefined || response.truncated === undefined) {
        throw new Error("Incomplete DEF tile response");
      }
      return {
        shapes: response.shapes,
        tiles: response.tiles,
        lod: response.lod,
        candidates: response.candidates,
        truncated: response.truncated,
      };
    });
  }

  dispose(): void {
    if (this.closed) return;
    this.closed = true;
    this.worker.terminate();
    this.failAll(new Error("DEF worker closed"));
  }

  private request<Result>(
    request: Record<string, unknown>,
    signal: AbortSignal | undefined,
    progress: ((value: DefIndexProgress) => void) | undefined,
    transfer: Transferable[] | undefined,
    project: (response: WorkerResponse) => Result,
  ): Promise<Result> {
    if (this.closed) return Promise.reject(new Error("DEF worker closed"));
    if (signal?.aborted) return Promise.reject(signal.reason ?? new Error("Request aborted"));
    const id = ++this.sequence;
    return new Promise<Result>((resolve, reject) => {
      const abort = signal ? () => {
        this.pending.delete(id);
        reject(signal.reason ?? new Error("Request aborted"));
      } : undefined;
      const item: Pending = {
        resolve: (response) => {
          try { resolve(project(response)); }
          catch (error) { reject(error instanceof Error ? error : new Error(String(error))); }
        },
        reject,
        progress,
        signal,
        abort,
      };
      this.pending.set(id, item);
      if (abort) signal!.addEventListener("abort", abort, { once: true });
      this.worker.postMessage({ id, ...request }, transfer ?? []);
    });
  }

  private receive(response: WorkerResponse): void {
    const pending = this.pending.get(response.id);
    if (!pending) return;
    if (response.type === "progress") {
      if (response.stage && response.percent !== undefined) {
        pending.progress?.({ stage: response.stage, percent: response.percent, parsedShapes: response.parsedShapes });
      }
      return;
    }
    this.pending.delete(response.id);
    if (pending.abort && pending.signal) pending.signal.removeEventListener("abort", pending.abort);
    if (response.type === "error") pending.reject(new Error(response.error ?? "DEF worker failed"));
    else pending.resolve(response);
  }

  private failAll(error: Error): void {
    for (const pending of this.pending.values()) {
      if (pending.abort && pending.signal) pending.signal.removeEventListener("abort", pending.abort);
      pending.reject(error);
    }
    this.pending.clear();
  }
}
