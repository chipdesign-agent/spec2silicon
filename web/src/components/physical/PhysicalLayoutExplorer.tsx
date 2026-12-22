/**
 * 物理版图浏览器：下载真实归档正文 → 校验 → 解析 → 3D 渲染 + 层面板 + 检视器。
 *
 * 数据链路全部是**已有**端点，不新增后端：
 * `GET /api/v3/implementation/orfs-runs/{run}/artifacts/{name}`
 * （前端 `api.orfsArtifact`，响应头带 `X-Artifact-Checksum` / `X-Artifact-Version`）。
 *
 * 五条不得越过的线：
 * 1. 只下载归档名单里**真的存在**的键。名单没给 `6_final.gds` 就显示「无版图正文」，
 *    绝不因为 ORFS 一般会产出 GDS 而假装有一项。
 * 2. 渲染前先做字节校验：能用 SubtleCrypto 就重算 SHA-256 与报告名单比对（与
 *    `lib/reportEvidence.verifyDownload` 同一口径）；浏览器没有 SubtleCrypto 时才退回
 *    比对响应头，并在界面上**明确标注这只是头部一致性**，不写成「已校验字节」。
 * 3. 校验不通过就拒绝出图：宁可空着，也不把一份对不上号的字节当成归档版图渲染出来。
 * 4. ODB 没有解析器就明说 NOT_AVAILABLE，不把目录型二进制硬当文本解析后交差。
 * 5. 所有不完美计数（截断、跳过、未识别记录、三角化退化、丢标注）原样上屏。
 */
import { useCallback, useImperativeHandle, type Ref, useEffect, useId, useMemo, useRef, useState } from "react";

import { ApiError } from "../../api/shared";
import type { DownloadedArtifactV3 } from "../../api/enterprise";
import type { WorkspaceClient } from "../../api/workspace";
import { ReviewTools } from "../DesignCollaboration";
import { ORFS_DEF_PREVIEW_LIMIT, ORFS_DOWNLOAD_LIMIT, orfsArtifactRole, type OrfsArtifactView } from "../../api/orfs";
import { triggerDownload } from "../../lib/download";
import { LayerRegistry } from "../../lib/physical/layers";
import type { LayoutProfile } from "../../lib/physical/spatial";
import { flattenGds, siliconView, parseGdsLibrary, type GdsInstanceMode, type GdsLibrary } from "../../lib/physical/gds";
import { decodeDefText } from "../../lib/physical/defBytes";
import { parseDef } from "../../lib/physical/def";
import { DefTileWorkerClient, type DefIndexProgress } from "../../lib/physical/defTileClient";
import type { DefTileResult } from "../../lib/physical/defTiles";
import { describePhysicalShape, physicalLayerEntries } from "../../lib/physical/physicalScene";
import {
  DEFAULT_PHYSICAL_VIEWER_STATE,
  type PhysicalPick,
  type PhysicalViewerState,
  type PhysicalViewerStats,
} from "../../lib/physical/physicalViewer";
import type { PhysicalBBox, PhysicalDesign, PhysicalShape } from "../../lib/physical/model";
import { PhysicalLayoutViewer } from "./PhysicalLayoutViewer";
import { PhysicalLayerPanel } from "./PhysicalLayerPanel";
import { PhysicalToolIcon } from "./PhysicalToolIcon";
import { summarizeRegion, type Diagnostics } from "../../lib/physical/regionReview";
import type { RegionContext } from "../../api/physicalRisk";
import { LayoutAnalysis } from "./LayoutAnalysis";
import { LayoutTools } from "./LayoutTools";
import { ruler } from "../../lib/physical/spatial";
import { useI18n, useT, useTf } from "../../i18n/I18nContext";

/** 这个归档键能不能变成图形。`odb` 是**已知格式但没有解析器**，与 unknown 分开报。 */
export type LayoutFormat = "def" | "gds" | "odb" | "unknown";

export function layoutFormat(name: string): LayoutFormat {
  const lower = name.toLowerCase();
  if (lower.endsWith(".def")) return "def";
  if (lower.endsWith(".gds")) return "gds";
  if (lower.endsWith(".odb")) return "odb";
  return "unknown";
}

/**
 * 默认可视化目标：DEF 优先（带网络、引脚、布局行，信息量比纯几何的 GDS 大），
 * 其次 GDS；同类里名字含 `final` 的优先。名单一个都没给时返回 null——不猜文件名。
 */
export function pickLayoutArtifact(artifacts: readonly OrfsArtifactView[]): OrfsArtifactView | null {
  const candidates = artifacts.filter((item) => orfsArtifactRole(item.name) === "layout");
  if (candidates.length === 0) {
    return null;
  }
  const rank = (item: OrfsArtifactView): number => {
    const format = layoutFormat(item.name);
    const formatRank = format === "def" ? 0 : format === "gds" ? 1 : format === "odb" ? 2 : 3;
    const finalRank = item.name.toLowerCase().includes("final") ? 0 : 1;
    return formatRank * 10 + finalRank;
  };
  return [...candidates].sort((left, right) => rank(left) - rank(right) || left.name.localeCompare(right.name))[0] ?? null;
}

/** 去掉 `sha256:` 前缀并归一大小写；空串按「没有」处理，不参与比对。 */
function normalizeChecksum(value: string | null): string | null {
  if (value === null) return null;
  const trimmed = value.trim().toLowerCase();
  if (trimmed === "") return null;
  const colon = trimmed.lastIndexOf(":");
  return colon >= 0 ? trimmed.slice(colon + 1) : trimmed;
}

/** 名单里的 checksum 与响应头里的对不上 → 拒绝出图。缺任一侧只能标「未校验」。 */
export function headerChecksumState(
  inventoried: string | null,
  downloaded: string | null,
): "match" | "mismatch" | "unverified" {
  const left = normalizeChecksum(inventoried);
  const right = normalizeChecksum(downloaded);
  if (left === null || right === null) return "unverified";
  return left === right ? "match" : "mismatch";
}

/** 本次下载的可信程度，直接决定界面上那句话怎么写。 */
export type ArtifactVerification = "bytes" | "header" | "unverified";

/** 重算 SHA-256；环境没有 SubtleCrypto（非安全上下文）时返回 null，由调用方降级说明。 */
export async function digestBytes(bytes: Uint8Array): Promise<string | null> {
  const subtle = typeof globalThis.crypto === "undefined" ? undefined : globalThis.crypto.subtle;
  if (subtle === undefined) {
    return null;
  }
  try {
    const hash = await subtle.digest("SHA-256", bytes as unknown as BufferSource);
    return Array.from(new Uint8Array(hash), (byte) => byte.toString(16).padStart(2, "0")).join("");
  } catch {
    return null;
  }
}

/**
 * 校验顺序：先看响应头与名单是否一致（不一致直接否），再尽量重算字节摘要。
 * 字节层面不一致同样否；算不出摘要时降级成 `header`，不冒充 `bytes`。
 */
export async function verifyArtifact(
  bytes: Uint8Array,
  inventoried: string | null,
  header: string | null,
): Promise<{ state: ArtifactVerification; rejected: boolean }> {
  const headState = headerChecksumState(inventoried, header);
  if (headState === "mismatch") {
    return { state: "header", rejected: true };
  }
  const expected = normalizeChecksum(inventoried) ?? normalizeChecksum(header);
  if (expected === null) {
    return { state: "unverified", rejected: false };
  }
  const actual = await digestBytes(bytes);
  if (actual === null) {
    return { state: headState === "match" ? "header" : "unverified", rejected: false };
  }
  return { state: "bytes", rejected: actual !== expected };
}

type Phase =
  | { kind: "idle" }
  | { kind: "loading"; name: string }
  | { kind: "ready"; name: string; bytes: number; verification: ArtifactVerification; verifiedHash: string | null; version: string | null }
  | { kind: "unsupported"; name: string }
  | { kind: "error"; message: string };

function describeError(error: unknown): string {
  if (error instanceof ApiError) return `${error.code} (${error.status}): ${error.message}`;
  if (error instanceof Error) return error.message;
  return "Request failed.";
}

function layoutDownloadLimit(format: LayoutFormat): number {
  return format === "def" && typeof Worker !== "undefined" ? ORFS_DEF_PREVIEW_LIMIT : ORFS_DOWNLOAD_LIMIT;
}

export { decodeDefText };

async function readDef(bytes:Uint8Array,registry:LayerRegistry,signal:AbortSignal):Promise<PhysicalDesign>{
  signal.throwIfAborted();
  if(bytes.length<1024*1024||typeof Worker==="undefined")return parseDef(decodeDefText(bytes),{registry});
  const client = new DefTileWorkerClient();
  try{
    const indexed = await client.index(bytes, signal);
    const region = indexed.design.die ?? { minX: 0, minY: 0, maxX: 1, maxY: 1 };
    const tile = await client.query(region, null, signal);
    return {
      ...indexed.design,
      shapes: tile.shapes,
      limits: {
        ...indexed.design.limits,
        shapesTruncated: indexed.design.limits.shapesTruncated || tile.truncated,
      },
    };
  }finally{
    client.dispose();
  }
}

/**
 * 画布与侧栏并排所需的最小容器宽度：侧栏固定占 240–320px，再窄下去
 * `minmax(0, 1fr)` 的画布列会被挤成几十像素，3D 视图等于没有，只能纵向堆叠。
 */
export const MIN_SPLIT_WIDTH = 720;

function byteSizeText(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KiB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MiB`;
}

function extentText(shape: PhysicalShape, design: PhysicalDesign): string {
  const per = design.units.dbuInMicrons;
  const w = Math.max(0, shape.bbox.maxX - shape.bbox.minX) * per;
  const h = Math.max(0, shape.bbox.maxY - shape.bbox.minY) * per;
  return `${w.toFixed(3)} × ${h.toFixed(3)} µm`;
}

export type Corner = "NE" | "NW" | "SE" | "SW";
export type LayoutNavigator = { locate: (scope: Corner | "box" | "whole") => boolean };

interface DefTileViewState extends DefTileResult {
  loaded: number;
}

export function PhysicalLayoutExplorer({
  api, runId, artifacts, runs=[], onRegion, onAskChange, onAskExplain, navigatorRef, height = 460, workspace = false,
}: {
  api: WorkspaceClient;
  onRegion?: (context:RegionContext|null)=>void;
  onAskChange?: ()=>void;
  onAskExplain?: ()=>void;
  navigatorRef?: Ref<LayoutNavigator>;
  runId: string;
  /** 报告里的真实归档名单；null = 报告还没产出。 */
  artifacts: readonly OrfsArtifactView[] | null;
  height?: number;
  runs?: readonly import("../../api/orfs").OrfsRunView[];
  workspace?: boolean;
}) {
  const t = useT();
  const tf = useTf();
  const registryRef = useRef<LayerRegistry | null>(null);
  if (registryRef.current === null) {
    registryRef.current = new LayerRegistry();
  }
  const registry = registryRef.current;
  /** GDS 的 structure 库：留在内存里，切「实例画法」不必重新下载。 */
  const gdsLibraryRef = useRef<GdsLibrary | null>(null);
  const rawRef = useRef<DownloadedArtifactV3 | null>(null);
  const tileClientRef = useRef<DefTileWorkerClient | null>(null);
  const defMetadataRef = useRef<PhysicalDesign | null>(null);
  const lastViewportRef = useRef<PhysicalBBox | null>(null);
  const tileRequestRef = useRef(0);
  const pendingTileRef = useRef<AbortController | null>(null);

  const candidates = useMemo(
    () => (artifacts ?? []).filter((item) => layoutFormat(item.name) !== "unknown"),
    [artifacts],
  );
  const preferred = useMemo(() => pickLayoutArtifact(artifacts ?? []), [artifacts]);
  const [name, setName] = useState("");
  const [phase, setPhase] = useState<Phase>({ kind: "idle" });
  const [design, setDesign] = useState<PhysicalDesign | null>(null);
  const [defIndex, setDefIndex] = useState<{ parsedShapes: number; vertices: number; incomplete: boolean; elapsedMs: number } | null>(null);
  const [indexProgress, setIndexProgress] = useState<DefIndexProgress | null>(null);
  const [tileView, setTileView] = useState<DefTileViewState | null>(null);
  const [tileFit, setTileFit] = useState(true);
  const [tileBusy, setTileBusy] = useState(false);
  const hasTileViewRef = useRef(false);
  const [tileError, setTileError] = useState("");
  const [profile, setProfile] = useState<LayoutProfile>("full");
  const [overlay, setOverlay] = useState<PhysicalDesign | null>(null);
  const [overlayError, setOverlayError] = useState("");
  const pendingOverlay = useRef<AbortController | null>(null);
  const rendered = profile === "silicon" && overlay ? overlay : design;
  const [instances, setInstances] = useState<GdsInstanceMode>("outlines");
  const [viewerState, setViewerState] = useState<PhysicalViewerState>(DEFAULT_PHYSICAL_VIEWER_STATE);
  const [picked, setPicked] = useState<(PhysicalPick & {located?:boolean}) | null>(null);
  const [stack, setStack] = useState<PhysicalPick[]>([]);
  const [stats, setStats] = useState<PhysicalViewerStats | null>(null);
  /** 外壳给的宽度才是真相：视口宽度会因为侧栏、抽屉一起变，量容器不会误判。 */
  const gridRef = useRef<HTMLDivElement | null>(null);
  const [splitView, setSplitView] = useState(true);
  const inspectorId = useId();
  const [rightPanel, setRightPanel] = useState<"layers" | "inspect" | "analysis" | null>(null);
  const zh=useI18n().lang==="zh";
  const [observations,setObservations]=useState<Diagnostics[]>([]);
  const remember=useCallback((data:Diagnostics)=>{
    setObservations(prev=>[data,...prev.filter(item=>item.source!==data.source)].slice(0,5));
  },[]);
  const [boxing,setBoxing]=useState(false);
  const regionDialog=useRef<HTMLDialogElement>(null);
  const [measuring, setMeasuring] = useState(false);
  const [points, setPoints] = useState<{ x: number; y: number }[]>([]);
  const [measureUnavailable, setMeasureUnavailable] = useState(false);
  const [viewEpoch, setViewEpoch] = useState(0);
  useEffect(() => {
    setObservations([]);
    setMeasuring(false); setBoxing(false);
    setPoints([]);
    setMeasureUnavailable(false);
    setViewerState(DEFAULT_PHYSICAL_VIEWER_STATE);
  }, [runId, name]);
  function resetView() {
    pendingOverlay.current?.abort();
    setProfile("full");
    setOverlayError("");
    setObservations([]);
    setViewerState(DEFAULT_PHYSICAL_VIEWER_STATE);
    setPoints([]);
    setMeasuring(false); setBoxing(false);
    setMeasureUnavailable(false);
    setPicked(null);
    setStack([]);
    setViewEpoch((epoch) => epoch + 1);
    applyInstances("outlines");
  }
  function recordPoint(point: { x: number; y: number } | null) {
    setMeasureUnavailable(point === null);
    if (point !== null) setPoints((previous) => previous.length >= 2 ? [point] : [...previous, point]);
  }
  const hasDesign = design !== null;

  // 只在真有版图可画时挂观察器：空态下这块区域还没渲染出来。
  useEffect(() => {
    if (workspace || !hasDesign) return;
    const host = gridRef.current;
    if (host === null) return;
    const update = (): void => setSplitView(host.clientWidth >= MIN_SPLIT_WIDTH);
    update();
    if (typeof ResizeObserver === "undefined") {
      window.addEventListener("resize", update);
      return () => window.removeEventListener("resize", update);
    }
    const observer = new ResizeObserver(update);
    observer.observe(host);
    return () => observer.disconnect();
  }, [hasDesign, workspace]);

  // 名单变化时跟着换默认目标；用户手工选过的名字仍在新名单里就不动。
  useEffect(() => {
    setName((prev) => (candidates.some((item) => item.name === prev) ? prev : preferred?.name ?? ""));
  }, [candidates, preferred]);

  // 下载 → 校验 → 解析。换名字 / 换 run 重跑；换实例模式走下面的同步分支，不重下。
  useEffect(() => {
    let cancelled = false;
    const controller = new AbortController();
    pendingOverlay.current?.abort();
    setOverlay(null);
    setOverlayError("");
    setProfile("full");
    gdsLibraryRef.current = null;
    rawRef.current = null;
    tileClientRef.current?.dispose();
    tileClientRef.current = null;
    defMetadataRef.current = null;
    lastViewportRef.current = null;
    pendingTileRef.current?.abort();
    pendingTileRef.current = null;
    setDefIndex(null);
    setIndexProgress(null);
    setTileView(null);
    hasTileViewRef.current = false;
    setTileFit(true);
    setTileBusy(false);
    setTileError("");
    setDesign(null);
    setPicked(null);
    setStack([]);
    setStats(null);
    if (name === "" || runId === "") {
      // 没有 run 就没有可请求的端点；拼一个空 runId 只会得一个无意义的 404。
      setPhase({ kind: "idle" });
      return () => controller.abort();
    }
    const format = layoutFormat(name);
    if (format !== "def" && format !== "gds") {
      setPhase({ kind: "unsupported", name });
      return () => controller.abort();
    }
    const row = (artifacts ?? []).find((item) => item.name === name) ?? null;
    const limit = layoutDownloadLimit(format);
    if (row?.size_bytes != null && row.size_bytes > limit) {
      const size = byteSizeText(row.size_bytes);
      const maximum = byteSizeText(limit);
      setPhase({ kind: "error", message: zh
        ? `${name}（${size}）超出版图预览上限（${maximum}）。`
        : `${name} (${size}) exceeds the layout preview limit (${maximum}).` });
      return () => controller.abort();
    }
    setPhase({ kind: "loading", name });
    void (async () => {
      try {
        const artifact = await api.orfsArtifact(runId, name, controller.signal, limit);
        const bytes = new Uint8Array(await artifact.blob.arrayBuffer());
        if (controller.signal.aborted || cancelled) {
          return;
        }
        const check = await verifyArtifact(bytes, row?.checksum ?? null, artifact.checksum);
        if (check.rejected) {
          // 字节与报告对不上：宁可不出图，也不把一份来路存疑的版图当成归档结果画出来。
          setPhase({ kind: "error", message: tf("phys.explorer.rejected", { name }) });
          return;
        }
        rawRef.current = artifact;
        let next: PhysicalDesign;
        if (format === "def" && typeof Worker !== "undefined" && bytes.length >= 1024 * 1024) {
          const client = new DefTileWorkerClient();
          tileClientRef.current = client;
          const indexed = await client.index(bytes, controller.signal, (progress) => {
            if (!cancelled) setIndexProgress(progress);
          });
          if (cancelled || controller.signal.aborted) return;
          defMetadataRef.current = indexed.design;
          setDefIndex({
            parsedShapes: indexed.parsedShapes,
            vertices: indexed.vertices,
            incomplete: indexed.incomplete,
            elapsedMs: indexed.elapsedMs,
          });
          const region = indexed.design.die ?? { minX: 0, minY: 0, maxX: 1, maxY: 1 };
          lastViewportRef.current = region;
          next = {
            ...indexed.design,
            shapes: [],
          };
          setIndexProgress(null);
        } else if (format === "def") {
          next = await readDef(bytes, registry, controller.signal);
        } else {
          next = (() => {
            const library = parseGdsLibrary(bytes);
            gdsLibraryRef.current = library;
            return flattenGds(library, { registry, instances });
          })();
        }
        if(cancelled||controller.signal.aborted)return;
        setDesign(next);
        setPhase({
          kind: "ready",
          name,
          bytes: artifact.blob.size,
          verification: check.state,
          verifiedHash: check.state==="bytes" ? (normalizeChecksum(row?.checksum ?? null) ?? normalizeChecksum(artifact.checksum)) : null,
          version: artifact.version,
        });
      } catch (error) {
        if (controller.signal.aborted || cancelled) {
          return;
        }
        setPhase({ kind: "error", message: `${name}: ${describeError(error)}` });
      }
    })();
    return () => {
      cancelled = true;
      pendingOverlay.current?.abort();
      pendingTileRef.current?.abort();
      if (tileClientRef.current) tileClientRef.current.dispose();
      tileClientRef.current = null;
      defMetadataRef.current = null;
      controller.abort();
    };
    // `instances` / `tf` 故意不进依赖：实例模式改的是内存里的展平，语言切换不该触发重下载。
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [api, runId, name, registry, artifacts]);

  /** GDS 换「实例画法」：库已在内存里，只重新展平，不再走网络。 */
  const applyInstances = useCallback((mode: GdsInstanceMode): void => {
    setInstances(mode);
    const library = gdsLibraryRef.current;
    if (library === null) {
      return;
    }
    setDesign(flattenGds(library, { registry, instances: mode }));
    setPicked(null);
    setStack([]);
  }, [registry]);

  const shapeById = useMemo(() => {
    const map = new Map<string, PhysicalShape>();
    if (rendered !== null) {
      for (const shape of rendered.shapes) {
        map.set(shape.id, shape);
      }
    }
    return map;
  }, [rendered]);

  const layerEntries = useMemo(
    () => (rendered === null ? [] : physicalLayerEntries(rendered, registry, viewerState.visibleLayers, viewerState.zScale ?? undefined)),
    [rendered, registry, viewerState.visibleLayers, viewerState.zScale],
  );

  const netNames = useMemo(() => {
    if (design === null) return [];
    if (design.source === "def" && design.nets.length > 0) {
      return design.nets.slice(0, 500).map((net) => net.name);
    }
    const seen: string[] = [];
    const used = new Set<string>();
    for (const shape of design.shapes) {
      const net = shape.net;
      if (net === undefined || net === "" || used.has(net)) continue;
      used.add(net);
      seen.push(net);
      if (seen.length >= 500) break;
    }
    return seen;
  }, [design]);

  const patchState = useCallback((patch: Partial<PhysicalViewerState>) => {
    setViewerState((prev) => ({ ...prev, ...patch }));
  }, []);

  const queryDefTiles = useCallback((region: PhysicalBBox): void => {
    const client = tileClientRef.current;
    const metadata = defMetadataRef.current;
    if (client === null || metadata === null) return;
    pendingTileRef.current?.abort();
    const controller = new AbortController();
    pendingTileRef.current = controller;
    const requestId = ++tileRequestRef.current;
    setTileBusy(true);
    setTileFit(!hasTileViewRef.current);
    setTileError("");
    void client.query(region, viewerState.visibleLayers, controller.signal).then((tile) => {
      if (controller.signal.aborted || requestId !== tileRequestRef.current) return;
      lastViewportRef.current = region;
      const next: PhysicalDesign = {
        ...metadata,
        shapes: tile.shapes,
        limits: {
          ...metadata.limits,
          shapesTruncated: metadata.limits.shapesTruncated || tile.truncated,
        },
      };
      setDesign(next);
      if (profile === "silicon" && gdsLibraryRef.current) {
        setOverlay(siliconView(next, gdsLibraryRef.current, registry));
      }
      setTileView({ ...tile, loaded: tile.shapes.length });
      hasTileViewRef.current = true;
      setPicked(null);
      setStack([]);
      setViewerState((previous) => ({ ...previous, selectedShapeIds: null }));
    }).catch((error: unknown) => {
      if (!controller.signal.aborted && requestId === tileRequestRef.current) {
        setTileError(describeError(error));
      }
    }).finally(() => {
      if (requestId === tileRequestRef.current) setTileBusy(false);
    });
  }, [profile, registry, viewerState.visibleLayers]);

  const visibleLayerKey = viewerState.visibleLayers === null
    ? "all"
    : [...viewerState.visibleLayers].sort().join("\u0000");
  useEffect(() => {
    if (phase.kind !== "ready" || tileClientRef.current === null) return;
    const region = lastViewportRef.current ?? defMetadataRef.current?.die;
    if (region) queryDefTiles(region);
  }, [name, phase.kind, queryDefTiles, runId, visibleLayerKey]);

  const handleViewportChange = useCallback((region: PhysicalBBox): void => {
    lastViewportRef.current = region;
    if (phase.kind === "ready" && tileClientRef.current !== null) queryDefTiles(region);
  }, [phase.kind, queryDefTiles]);

  const pickShapeIds = (ids: readonly string[] | null): void => {
    patchState({ selectedShapeIds: ids === null || ids.length === 0 ? null : new Set(ids) });
  };

  const pickedShape = picked === null ? null : shapeById.get(picked.shapeId) ?? null;
  const isGds = design?.source === "gds";
  const ready = phase.kind === "ready";
  const box = useMemo(() => {
    if (viewerState.display?.region) return viewerState.display.region;
    if (!pickedShape || pickedShape.id.startsWith("gds:")) return;
    const {minX, minY, maxX, maxY} = pickedShape.bbox;
    // A DEF point or zero-width segment still needs a non-empty review window.
    return {minX, minY, maxX: Math.max(minX + 1, maxX), maxY: Math.max(minY + 1, maxY)};
  }, [viewerState.display?.region, pickedShape]);
  const trial=runs.find(run=>run.runId===runId)?.change;
  useEffect(()=>{
    if (trial && design?.source==="def" && ready) setRightPanel("analysis");
  },[design,trial,ready]);
  const verifiedFinal=phase.kind==="ready" && name==="6_final.def" && name===phase.name &&
    !!phase.verifiedHash && phase.verifiedHash===normalizeChecksum(candidates.find(a=>a.name===name)?.checksum??null);
  function selectRegion(region?: PhysicalBBox) {
    setPicked(null);
    setStack([]);
    setMeasuring(false);
    setMeasureUnavailable(false);
    setBoxing(false);
    patchState({ selectedShapeIds: null, highlightNet: null,
      display: { ...viewerState.display, region, focus: region } });
  }

  useImperativeHandle(navigatorRef, () => ({
    locate(scope) {
      if (scope === "whole") { selectRegion(); return true; }
      if (!verifiedFinal || !design?.units.plausible || design.source !== "def") return false;
      if (scope === "box") {
        selectRegion();
        setBoxing(true);
        return true;
      }
      if (!design.die) return false;
      const { minX, minY, maxX, maxY } = design.die;
      const x = Math.floor((minX + maxX) / 2), y = Math.floor((minY + maxY) / 2);
      if (x <= minX || y <= minY) return false;
      selectRegion({
        minX: scope.endsWith("E") ? x : minX, maxX: scope.endsWith("E") ? maxX : x,
        minY: scope.startsWith("N") ? y : minY, maxY: scope.startsWith("N") ? maxY : y,
      });
      return true;
    },
  }));
  const gdsHash = normalizeChecksum(candidates.find(a => a.name === "6_final.gds")?.checksum ?? null);
  const renderState = useMemo(() => ({ ...viewerState, display: { ...viewerState.display, profile } }), [viewerState, profile]);
  async function switchProfile(next: LayoutProfile) {
    pendingOverlay.current?.abort();
    setOverlayError("");
    setProfile(next);
    if (isGds) {
      if (next === "silicon") applyInstances("shapes");
      else if (profile === "silicon") applyInstances("outlines");
      return;
    }
    if (next !== "silicon" || overlay || !design || !verifiedFinal || !gdsHash) return;
    const request = new AbortController();
    pendingOverlay.current = request;
    try {
      const file = await api.orfsArtifact(runId, "6_final.gds", request.signal);
      const bytes = new Uint8Array(await file.blob.arrayBuffer());
      const check = await verifyArtifact(bytes, gdsHash, file.checksum);
      if (request.signal.aborted) return;
      if (check.rejected || check.state !== "bytes") throw new Error("GDS SHA-256 verification failed");
      setOverlay(siliconView(design, parseGdsLibrary(bytes), registry));
    } catch (error) {
      if (request.signal.aborted) return;
      setOverlayError(describeError(error));
      setProfile("full");
    }
  }
  const review=useMemo(()=>{
    if (!box || !design?.units.plausible || !onRegion || phase.kind!=="ready"
        || !verifiedFinal || design.source !== "def" || box.minX>=box.maxX || box.minY>=box.maxY) return null;
    const selected:string[]=[];
    for(const id of viewerState.selectedShapeIds??[]){
      if (id.startsWith("gds:")) continue;
      const shape=shapeById.get(id);
      selected.push(shape ? Array.from(new Set([shape.layer,shape.label,shape.net,shape.instance].filter(Boolean))).join(" ") || id : id);
      if(selected.length===8)break;
    }
    return summarizeRegion(design,{bbox_dbu:box,um_per_dbu:design.units.dbuInMicrons,
      def_checksum:"sha256:"+phase.verifiedHash},observations,selected,viewerState.highlightNet);
  },[design,box,name,onRegion,phase,observations,shapeById,viewerState.selectedShapeIds,viewerState.highlightNet]);
  useEffect(()=>{onRegion?.(review)},[onRegion,review]);

  return (
    <div className={workspace ? "physical-layout-workspace" : "stack"} style={{ gap: workspace ? 0 : "10px" }}
      onKeyDown={(event) => {
        if (event.key === "Escape" && (measuring||boxing)) { event.stopPropagation(); setMeasuring(false); setBoxing(false); }
      }}>
      <div className="row" style={{ gap: "8px", alignItems: "flex-end", flexWrap: "wrap" }}>
        <label className="stack" style={{ gap: "4px", fontSize: "0.75rem" }}>
          <span className="muted">{t("phys.explorer.target")}</span>
          <select value={name} onChange={(event) => setName(event.target.value)} disabled={candidates.length === 0}>
            {candidates.length === 0 ? <option value="">{t("phys.explorer.noBody")}</option> : null}
            {candidates.map((item) => (
              <option key={item.name} value={item.name}>{`${item.name} · ${layoutFormat(item.name).toUpperCase()}`}</option>
            ))}
          </select>
        </label>
        <button
          type="button"
          disabled={!ready}
          title={t("phys.explorer.saveHint")}
          onClick={() => {
            const raw = rawRef.current;
            if (raw !== null) triggerDownload(raw.blob, raw.filename || name);
          }}
        >
          {t("phys.explorer.save")}
        </button>
        {ready && <label className="stack" style={{ gap: 4, fontSize: "0.75rem" }}>
          <span className="muted">{zh ? "显示模式" : "Display mode"}</span>
          <select value={profile} onChange={e => void switchProfile(e.target.value as LayoutProfile)}>
            <option value="full">Full Detail</option>
            <option value="performance">Performance</option>
            <option value="routing">Routing</option>
            <option value="silicon" disabled={!isGds && !(verifiedFinal && gdsHash)}>Silicon</option>
          </select>
        </label>}
        {overlayError && <span role="alert">{overlayError}</span>}
        {profile === "silicon" && !isGds && <small>{overlay ? "DEF + GDS · SHA-256" : "Loading GDS…"}</small>}
        {indexProgress && <small role="status">{zh
          ? `${indexProgress.stage === "parse" ? "解析 DEF" : "建立空间索引"} ${indexProgress.percent}%`
          : `${indexProgress.stage === "parse" ? "Parsing DEF" : "Indexing geometry"} ${indexProgress.percent}%`}</small>}
        {tileView && <small className="muted" role="status">
          {zh
            ? `${tileView.lod === "detail" ? "区域细节" : tileView.lod === "regional" ? "区域预览" : "全景概览"} · ${tileView.loaded.toLocaleString()} 个形状 · ${tileView.tiles} 个网格${tileBusy ? " · 更新中" : ""}`
            : `${tileView.lod} · ${tileView.loaded.toLocaleString()} shapes · ${tileView.tiles} tiles${tileBusy ? " · updating" : ""}`}
          {tileView.truncated ? (zh ? " · 当前缩放级别为抽样" : " · sampled at this zoom") : ""}
        </small>}
        {tileError && <small className="inline-error" role="alert">{tileError}</small>}
        {rendered && (defIndex?.incomplete || (tileView?.lod === "detail" && tileView.truncated) || rendered.limits.verticesTruncated) && <small role="status">{zh ? "索引预算已截断" : "DEF index budget reached"}</small>}
        {rendered && stats?.scene && <small className="muted">
          {design?.source === "def" && defIndex
            ? `${zh ? "载入" : "Loaded"} ${rendered.shapes.length.toLocaleString()} / ${defIndex.parsedShapes.toLocaleString()}`
            : `${zh ? "解析" : "Parsed"} ${rendered.shapes.length}`}
          {` · ${zh ? "绘制" : "Drawn"} ${stats.scene.drawn} · ${zh ? "聚合" : "Aggregated"} ${stats.scene.aggregated ?? 0} · ${zh ? "简化" : "Simplified"} ${stats.scene.simplified} · ${zh ? "未绘制" : "Omitted"} ${stats.scene.skippedShapes - (stats.scene.aggregated ?? 0)}`}
        </small>}
        {isGds ? (
          <label className="row" style={{ gap: "4px", fontSize: "0.75rem" }}>
            <span className="muted">{t("phys.explorer.instances")}</span>
            <select value={instances} disabled={profile === "silicon"} onChange={(event) => applyInstances(event.target.value as GdsInstanceMode)}>
              <option value="skip">{t("phys.explorer.instancesSkip")}</option>
              <option value="outlines">{t("phys.explorer.instancesOutlines")}</option>
              <option value="shapes">{t("phys.explorer.instancesShapes")}</option>
            </select>
          </label>
        ) : null}
        {ready ? (
          <span className="muted" style={{ fontSize: "0.75rem" }}>
            {tf("phys.explorer.loaded", {
              name: phase.name,
              size: byteSizeText(phase.bytes),
              version: phase.version ?? "—",
            })}
            {` · ${t(`phys.explorer.verify.${phase.verification}`)}`}
          </span>
        ) : null}
      </div>

      {artifacts !== null && artifacts.length > 0 && candidates.length === 0 ? (
        // 有名单但没有版图正文：说清楚是「后端没归档」，不是「前端画不出」。
        <p className="muted" style={{ margin: 0, fontSize: "0.8125rem" }}>{t("phys.explorer.noLayoutInInventory")}</p>
      ) : null}

      {phase.kind === "unsupported" ? (
        <p className="inline-error" style={{ margin: 0, fontSize: "0.8125rem" }}>
          {tf("phys.explorer.notAvailable", { name: phase.name })}
        </p>
      ) : phase.kind === "error" ? (
        <p role="alert" className="inline-error" style={{ margin: 0, fontSize: "0.8125rem" }}>{phase.message}</p>
      ) : null}

      <div
        ref={gridRef}
        data-testid={design === null ? undefined : "physical-grid"}
        className={workspace ? "physical-layout-stage" : undefined}
        style={workspace || design === null ? undefined : {
          display: "grid",
          gridTemplateColumns: splitView ? "minmax(0, 1fr) minmax(240px, 320px)" : "minmax(0, 1fr)",
          gap: "10px",
          alignItems: "start",
        }}>
        <div className={workspace ? "physical-viewport" : undefined}>
          <PhysicalLayoutViewer
            design={rendered}
            state={renderState}
            registry={registry}
            height={height}
            fill={workspace}
            fitOnDesignChange={tileFit}
            loading={phase.kind === "loading"}
            onStateChange={patchState}
            onStats={setStats}
            onViewportChange={design?.source === "def" ? handleViewportChange : undefined}
            resetViewToken={viewEpoch}
            onMeasurePoint={measuring ? recordPoint : undefined}
            measurePoints={points}
            onBox={boxing?region=>{
              setBoxing(false);
              if(!region){setMeasureUnavailable(true);return}
              selectRegion(region);
            }:undefined}
            tools={<div className="physical-view-tools" role="group" aria-label={t("physical.viewTools")}>
              <button type="button" className="button small" aria-pressed={measuring} disabled={!ready}
                onClick={() => { setBoxing(false); setMeasuring(!measuring); setMeasureUnavailable(false); if (!measuring) setPoints([]); }}>
                {t("physical.measure")}</button>
              <button type="button" className="button small" disabled={!ready} aria-pressed={boxing}
                onClick={()=>{setBoxing(!boxing);setMeasuring(false);setMeasureUnavailable(false)}}>{zh?"框选":"Box"}</button>
              {verifiedFinal && phase.kind==="ready" && <ReviewTools runId={runId} name={name} hash={phase.verifiedHash}
                region={viewerState.display?.region} net={viewerState.highlightNet} locate={selectRegion}/>}
              {verifiedFinal && design?.units.plausible && onRegion && <>
                <button type="button" className="button small" onClick={()=>regionDialog.current?.showModal()}>{zh?'坐标框选':'Box by coordinates'}</button>
                <dialog key={runId+name} ref={regionDialog} aria-label={zh?'坐标框选':'Box by coordinates'}>
                  <form className="stack" onSubmit={e=>{
                    e.preventDefault();
                    const data=new FormData(e.currentTarget);
                    const dbu=(key:string)=>Math.round(Number(data.get(key))/design.units.dbuInMicrons);
                    const region={minX:dbu('X1'),minY:dbu('Y1'),maxX:dbu('X2'),maxY:dbu('Y2')};
                    if(region.minX>=region.maxX || region.minY>=region.maxY || Math.max(region.maxX,region.maxY)>2147483647){
                      const input=e.currentTarget.querySelector('input')!;
                      input.setCustomValidity(zh?'请输入有效的左下角和右上角坐标':'Enter valid lower-left and upper-right coordinates');
                      input.reportValidity();return;
                    }
                    selectRegion(region);
                    regionDialog.current?.close();
                  }} onInput={e=>e.currentTarget.querySelector('input')?.setCustomValidity('')}>
                    {['X1','Y1','X2','Y2'].map(key=><label key={key}>{key} (µm) <input name={key} type="number" min="0" step="any" required/></label>)}
                    <button className="button">{zh?'应用选区':'Apply box'}</button>
                    <button className="button" type="button" onClick={()=>regionDialog.current?.close()}>{zh?'取消':'Cancel'}</button>
                  </form>
                </dialog>
              </>}
              {review && onAskExplain && <button type="button" className="button small" onClick={onAskExplain}>
                {zh ? "AI 分析选区" : "Analyze selection"}</button>}
              {box && onAskChange && <button type="button" className="button small" disabled={!review}
                title={review ? t("assistant.change") : (zh?"需要已校验的 6_final.def 和有效单位":"Requires verified 6_final.def and valid units")}
                onClick={onAskChange}>{zh?"AI 修改选区":"Ask for changes in region"}</button>}
              {points.length > 0 ? <button type="button" className="button small" onClick={() => { setPoints([]); setMeasureUnavailable(false); }}>
                {t("physical.clearMeasure")}</button> : null}
              <button type="button" className="button small" disabled={!ready} onClick={resetView}>{t("physical.resetView")}</button>
              <span className="muted physical-measure-status" role="status">{measureUnavailable ? t("physical.measureUnavailable")
                : points.length === 2 && design
                  ? ruler(points[0]!,points[1]!,design.units.dbuInMicrons)
                  : measuring ? t("physical.measureHint") : ""}</span>
            </div>}
            onPick={(next) => {
              setPicked(next);
              patchState({highlightNet:null,display:{...viewerState.display,region:undefined,focus:undefined}});
              setStack([]);
              pickShapeIds(next === null ? null : [next.shapeId]);
            }}
            onPickStack={(hits) => {
              setStack(hits);
              const first = hits[0] ?? null;
              setPicked(first);
              patchState({highlightNet:null,display:{...viewerState.display,region:undefined,focus:undefined}});
              pickShapeIds(first === null ? null : [first.shapeId]);
            }}
          />
        </div>
        {workspace ? <div className="physical-workbench-rail is-right" role="group"
          aria-label={t("physical.workbench.display")}>
          <button type="button" className="button small" aria-expanded={rightPanel==="analysis"} aria-controls={inspectorId}
            aria-label={zh?"版图分析与对比":"Layout analysis & comparison"} title={zh?"版图分析与对比":"Layout analysis & comparison"} disabled={!design}
            onClick={()=>setRightPanel(p=>p==="analysis"?null:"analysis")}>◎</button>
          {(["layers", "inspect"] as const).map((panel) => <button key={panel} type="button"
            className="button small" disabled={design === null}
            title={t(`physical.workbench.${panel}`)} aria-label={t(`physical.workbench.${panel}`)}
            aria-expanded={rightPanel === panel && design !== null} aria-controls={inspectorId}
            onClick={() => setRightPanel((current) => current === panel ? null : panel)}>
            <PhysicalToolIcon tool={panel} />
          </button>)}
        </div> : null}
        <div id={inspectorId} className={workspace ? "physical-layout-inspector" : undefined}
          hidden={design === null || (workspace && rightPanel === null)}
          onKeyDown={(event) => {
            if (workspace && event.key === "Escape") {
              event.stopPropagation();
              setRightPanel(null);
            }
          }}>
          {design !== null ? <div className="stack" style={{ gap: "10px", minWidth: 0 }}>
            {workspace && <div hidden={rightPanel!=="analysis"}>
              {design.source==="def"?<LayoutAnalysis verifiedFinal={verifiedFinal} onDiagnostics={remember} key={name+viewEpoch} design={design} runs={runs} runId={runId} state={viewerState}
                patch={p=>{setPicked(null);setStack([]);patchState(p)}}
                load={async(id,ref,signal)=>{
                  if (id === runId && ref.name === name && phase.kind === "ready"
                    && phase.verifiedHash && phase.verifiedHash === normalizeChecksum(ref.checksum)) return design;
                  const file=await api.orfsArtifact(id,ref.name,signal,layoutDownloadLimit(layoutFormat(ref.name)));
                  const bytes=new Uint8Array(await file.blob.arrayBuffer());
                  const check=await verifyArtifact(bytes,ref.checksum,file.checksum);
                  if(check.rejected||check.state!=="bytes")throw Error("SHA-256 verification unavailable or failed");
                  if(ref.name==="6_final.gds")return bytes;
                  if(ref.name==="6_final.def"){
                    if(phase.kind==="ready" && phase.name===ref.name && phase.verifiedHash &&
                      phase.verifiedHash===(normalizeChecksum(ref.checksum) ?? normalizeChecksum(file.checksum))) return design;
                    return readDef(bytes,new LayerRegistry(),signal);
                  }
                  return new TextDecoder().decode(bytes);
                }}/>:(zh?"请选择 DEF 进行坐标分析":"Select DEF for coordinate analysis")}
            </div>}
            {!workspace || rightPanel==="layers" ? <LayoutTools design={design} state={viewerState} patch={patchState} layers={layerEntries}
              inspect={s=>{setStack([]);setPicked(s?{located:true,shapeId:s.id,role:s.role,detail:describePhysicalShape(s),at:{x:s.bbox.minX,y:s.bbox.minY},height:0}:null)}}/>:null}
            {!workspace || rightPanel === "layers" ? <PhysicalLayerPanel
              entries={layerEntries}
              loading={phase.kind === "loading"}
              onVisibleChange={(visibleLayers) => patchState({ visibleLayers })}
            /> : null}

            <div className="stack" hidden={workspace && rightPanel !== "inspect"} style={{ gap: "4px", fontSize: "0.75rem" }}>
              <strong>{t("phys.inspector.title")}</strong>
              {netNames.length > 0 ? (
                <label className="row" style={{ gap: "4px" }}>
                  <span className="muted">{t("phys.inspector.net")}</span>
                  <select
                    value={viewerState.highlightNet ?? ""}
                    onChange={(event) => {
                      const net = event.target.value;
                      const ids = net === "" ? [] : design.shapes
                        .filter((shape) => shape.net === net)
                        .map((shape) => shape.id);
                      patchState({ highlightNet: net === "" ? null : net });
                      pickShapeIds(ids);
                    }}
                  >
                    <option value="">{t("phys.inspector.netNone")}</option>
                    {netNames.map((net) => <option key={net} value={net}>{net}</option>)}
                  </select>
                </label>
              ) : (
                <span className="muted">{t("phys.inspector.noNets")}</span>
              )}

              {pickedShape === null || picked === null ? (
                <p className="muted" style={{ margin: 0 }}>{t("phys.inspector.pickNothing")}</p>
              ) : (
                <div className="stack" style={{ gap: "2px" }}>
                  <span style={{ fontFamily: "ui-monospace, monospace" }}>{describePhysicalShape(pickedShape)}</span>
                  {!picked.located && <span className="muted">{`${t("phys.inspector.at")}: ${picked.at.x.toFixed(0)}, ${picked.at.y.toFixed(0)} dbu`}</span>}
                  <dl style={{ margin: 0, display: "grid", gridTemplateColumns: "auto 1fr", gap: "1px 8px" }}>
                    <dt>{t("phys.inspector.layer")}</dt>
                    <dd style={{ margin: 0 }}>
                      {pickedShape.gdsLayer === undefined
                        ? pickedShape.layer
                        : `${pickedShape.layer} (${pickedShape.gdsLayer}/${pickedShape.gdsDatatype ?? 0})`}
                    </dd>
                    {pickedShape.instance&&<><dt>Instance</dt><dd style={{margin:0,overflowWrap:"anywhere"}}>{pickedShape.instance}</dd></>}
                    {pickedShape.net&&<><dt>Net</dt><dd style={{margin:0,overflowWrap:"anywhere"}}>{pickedShape.net}</dd></>}
                    <dt>{t("phys.inspector.role")}</dt>
                    <dd style={{ margin: 0 }}>{t(`phys.shape.${pickedShape.role}`)}</dd>
                    <dt>{t("phys.inspector.kind")}</dt>
                    <dd style={{ margin: 0 }}>{pickedShape.kind}</dd>
                    <dt>{t("phys.inspector.bbox")}</dt>
                    <dd style={{ margin: 0, fontFamily: "ui-monospace, monospace" }}>
                      {`${pickedShape.bbox.minX},${pickedShape.bbox.minY} → ${pickedShape.bbox.maxX},${pickedShape.bbox.maxY} dbu`}
                      <br/>{[pickedShape.bbox.minX,pickedShape.bbox.minY,pickedShape.bbox.maxX,pickedShape.bbox.maxY].map(v=>(v*design.units.dbuInMicrons).toFixed(4)).join(" · ")} µm
                    </dd>
                    <dt>{t("phys.inspector.extent")}</dt>
                    <dd style={{ margin: 0 }}>{extentText(pickedShape, design)}</dd>
                    {pickedShape.kind === "path" ? (
                      <>
                        <dt>{t("phys.inspector.width")}</dt>
                        <dd style={{ margin: 0 }}>{`${pickedShape.width} dbu · ${t(`phys.width.${pickedShape.widthSource}`)}`}</dd>
                      </>
                    ) : null}
                    {pickedShape.instance !== undefined ? (
                      <>
                        <dt>{t("phys.inspector.instance")}</dt>
                        <dd style={{ margin: 0, fontFamily: "ui-monospace, monospace" }}>{pickedShape.instance}</dd>
                      </>
                    ) : null}
                    {pickedShape.cell !== undefined ? (
                      <>
                        <dt>{t("phys.inspector.cell")}</dt>
                        <dd style={{ margin: 0, fontFamily: "ui-monospace, monospace" }}>{pickedShape.cell}</dd>
                      </>
                    ) : null}
                  </dl>
                  {pickedShape.net !== undefined && pickedShape.net !== "" ? (
                    <button
                      type="button"
                      style={{ justifySelf: "start", fontSize: "0.6875rem" }}
                      onClick={() => {
                        const net = pickedShape.net!;
                        const shapeIds = design.shapes.filter((shape) => shape.net === net).map((shape) => shape.id);
                        patchState({ highlightNet: net });
                        pickShapeIds(shapeIds);
                      }}
                    >
                      {tf("phys.inspector.highlightNet", { net: pickedShape.net })}
                    </button>
                  ) : null}
                </div>
              )}

              {stack.length > 1 ? (
                <div className="stack" style={{ gap: "2px" }}>
                  <span className="muted">{tf("phys.inspector.stackCount", { count: stack.length })}</span>
                  <ul style={{ margin: 0, paddingLeft: "16px" }}>
                    {stack.map((hit) => {
                      const shape = shapeById.get(hit.shapeId) ?? null;
                      return (
                        <li key={hit.shapeId}>
                          <button
                            type="button"
                            style={{ background: "none", border: "none", color: "inherit", font: "inherit", padding: 0, cursor: "pointer" }}
                            onClick={() => {
                              setPicked(hit);
                              pickShapeIds([hit.shapeId]);
                            }}
                          >
                            {shape === null ? hit.detail : describePhysicalShape(shape)}
                          </button>
                        </li>
                      );
                    })}
                  </ul>
                </div>
              ) : null}
            </div>

            {!workspace || rightPanel === "inspect" ?
              <PhysicalHonestyPanel design={rendered ?? design} stats={stats} loading={phase.kind === "loading"} /> : null}
          </div> : null}
        </div>
      </div>
    </div>
  );
}

/**
 * 口径栏：解析与构建过程中**所有**不完美计数原样列出。
 *
 * 这块不是装饰。真实产物一次构建会截断/简化几何（见 `MAX_PHYSICAL_*`），若界面只写
 * 「已渲染」，读的人就会以为屏上是完整版图。没建过帧时显示「尚未构建」而不是 0。
 */
export function PhysicalHonestyPanel({
  design, stats, loading,
}: {
  design: PhysicalDesign;
  stats: PhysicalViewerStats | null;
  loading: boolean;
}) {
  const t = useT();
  const tf = useTf();
  const scene = stats?.scene ?? null;
  const drawn = stats?.drawn ?? null;
  const truncated = [
    design.limits.shapesTruncated ? t("phys.honest.shapesTruncated") : "",
    design.limits.verticesTruncated ? t("phys.honest.verticesTruncated") : "",
    design.limits.instancesTruncated ? t("phys.honest.instancesTruncated") : "",
  ].filter(Boolean);

  return (
    <details className="stack" style={{ gap: "4px", fontSize: "0.6875rem", borderTop: "1px solid var(--border)", paddingTop: "6px" }}>
      <summary style={{ cursor: "pointer" }}>{t("phys.honest.title")}</summary>

      <p style={{ margin: 0 }}>
        {tf("phys.honest.units", { dbu: design.units.dbuInMicrons, declared: design.units.declaredDbuInMicrons })}
      </p>
      {design.units.note !== null ? <p className="inline-error" style={{ margin: 0 }}>{design.units.note}</p> : null}

      <p style={{ margin: 0 }}>
        {tf("phys.honest.parsed", {
          shapes: design.stats.shapes,
          vertices: design.stats.vertices,
          components: design.stats.components,
          ports: design.stats.ports,
          nets: design.stats.nets,
          vias: design.stats.vias,
        })}
      </p>
      {truncated.length > 0 ? (
        <p className="inline-error" style={{ margin: 0 }}>{truncated.join(" · ")}</p>
      ) : (
        <p className="muted" style={{ margin: 0 }}>{t("phys.honest.noTruncation")}</p>
      )}
      <p className="muted" style={{ margin: 0 }}>
        {tf("phys.honest.skipped", {
          records: design.limits.unknownRecords,
          sections: design.limits.skippedSections,
          arrays: design.limits.skippedArrays,
          simplified: design.stats.simplified,
        })}
      </p>

      <p style={{ margin: 0 }}>
        {stats === null
          ? (loading ? t("phys.honest.building") : t("phys.honest.notBuilt"))
          : tf("phys.honest.rendered", {
            drawn: scene?.drawn ?? 0,
            layers: scene?.layers ?? 0,
            skipped: scene ? scene.skippedShapes - scene.belowResolution : 0,
            lod: scene?.belowResolution ?? 0,
            instanced: scene?.instanced ?? 0,
            simplified: scene?.simplified ?? 0,
            degenerate: scene?.degenerate ?? 0,
            centerLines: scene?.centerLines ?? 0,
            labels: scene?.labels ?? 0,
            dropped: drawn?.droppedLabels ?? 0,
            triangles: drawn?.triangles ?? 0,
            segments: drawn?.segments ?? 0,
            ms: stats.buildMs,
            status: stats.status,
          })}
      </p>
      {scene !== null ? (
        <p className="muted" style={{ margin: 0 }}>{tf("phys.honest.zScale", { scale: scene.zScale.toFixed(3) })}</p>
      ) : null}

      {design.warnings.length > 0 ? (
        <ul className="plain-list" style={{ margin: 0, paddingLeft: "14px" }}>
          {design.warnings.map((warning) => <li key={warning}>{warning}</li>)}
        </ul>
      ) : (
        <p className="muted" style={{ margin: 0 }}>{t("phys.honest.noWarnings")}</p>
      )}
    </details>
  );
}
