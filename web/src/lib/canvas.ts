/**
 * Canvas 展示规则（F 批）：把服务端投影翻译成标签/分组，不做任何推断。
 *
 * 硬边界：
 * - ``idle`` 显示 "not run"，绝不显示 passed；``modified`` 与 execution 分开；
 * - 工具徽章只说明绑定/执行状态，绑定不等于 PASS；
 * - 结构视图只展示服务端给的声明端口，缺 parser 时不画实例与连线。
 */
import type {
  CanvasAnchorFileV3,
  CanvasBundleFileV3,
  CanvasExecutionStatusV3,
  CanvasNodeAnchorV3,
  CanvasPatchChangeV3,
  CanvasProjectionV3,
  CanvasSourceKindV3,
  CanvasStageNodeV3,
  CanvasStructureStatusV3,
  CanvasToolBadgeV3,
  CanvasViewV3,
} from "../api/enterprise";
import { STAGE_ORDER, type Tone } from "./stages";

/** 与服务端 ``MAX_INSTRUCTION_BYTES`` 一致；客户端只做提前提示。 */
export const MAX_INSTRUCTION_BYTES = 8 * 1024;

export type PortDirection = "input" | "output" | "inout";

export function executionTone(status: CanvasExecutionStatusV3): Tone {
  switch (status) {
    case "passed":
      return "ok";
    case "failed":
    case "error":
    case "interrupted":
      return "bad";
    case "timeout":
    case "blocked":
      return "warn";
    case "queued":
    case "running":
      return "info";
    case "idle":
    case "not_installed":
    case "license_unavailable":
    case "unsupported":
    case "unknown":
    default:
      return "muted";
  }
}

/** 未执行的阶段必须一眼可辨：不把 idle 翻译成任何"通过"字样。 */
export function executionLabel(status: CanvasExecutionStatusV3): string {
  switch (status) {
    case "idle":
      return "not run";
    case "not_installed":
      return "not installed";
    case "license_unavailable":
      return "license unavailable";
    default:
      return status.replace(/_/g, " ");
  }
}

export function toolStateLabel(tool: CanvasToolBadgeV3): string {
  switch (tool.state) {
    case "unbound":
      return "tool unbound";
    case "selected":
      return "selected, not executed";
    case "executed":
      return "tool executed";
    case "fallback":
      return "tool fallback";
    default:
      return "tool unknown";
  }
}

export function toolStateTone(tool: CanvasToolBadgeV3): Tone {
  switch (tool.state) {
    case "executed":
      // 执行只说明工具跑过，不说明结论；因此用 info 而不是 ok。
      return "info";
    case "selected":
    case "fallback":
      return "warn";
    default:
      return "muted";
  }
}

export function toolDetail(tool: CanvasToolBadgeV3): string {
  return [tool.adapter, tool.ecosystem, tool.note].filter((part): part is string => Boolean(part)).join(" · ");
}

export function structureStatusLabel(status: CanvasStructureStatusV3): string {
  switch (status) {
    case "verified":
      return "verified topology";
    case "declared_only":
      return "declared only";
    case "unsupported":
      return "structure unavailable";
    default:
      return status;
  }
}

export function structureStatusTone(status: CanvasStructureStatusV3): Tone {
  switch (status) {
    case "verified":
      return "ok";
    case "declared_only":
      return "info";
    default:
      return "muted";
  }
}

export function structureSourceLabel(source: CanvasSourceKindV3): string {
  switch (source) {
    case "declared":
      return "specification";
    case "tool":
      return "approved parser";
    default:
      return "unknown";
  }
}

/** 端口按方向分组；服务端保证 port 节点带方向与位宽。 */
export function portsByDirection(
  projection: CanvasProjectionV3,
): Record<PortDirection, CanvasProjectionV3["nodes"]> {
  const groups: Record<PortDirection, CanvasProjectionV3["nodes"]> = {
    input: [],
    output: [],
    inout: [],
  };
  for (const node of projection.nodes) {
    if (node.kind !== "port" || node.direction === null) {
      continue;
    }
    groups[node.direction].push(node);
  }
  const byLabel = (left: { label: string }, right: { label: string }) =>
    left.label.localeCompare(right.label);
  groups.input.sort(byLabel);
  groups.output.sort(byLabel);
  groups.inout.sort(byLabel);
  return groups;
}

export function hasTopology(projection: CanvasProjectionV3): boolean {
  return projection.structure_status === "verified" && projection.edges.length > 0;
}

export interface StageLane {
  stage: string;
  attempts: CanvasStageNodeV3[];
}

function stageRank(stage: string): number {
  const index = STAGE_ORDER.indexOf(stage as (typeof STAGE_ORDER)[number]);
  return index === -1 ? STAGE_ORDER.length : index;
}

/** run → attempt → stage：历史失败保留，按阶段顺序与 attempt 升序展示。 */
export function trajectoryLanes(nodes: readonly CanvasStageNodeV3[]): StageLane[] {
  const byStage = new Map<string, CanvasStageNodeV3[]>();
  for (const node of nodes) {
    const bucket = byStage.get(node.stage);
    if (bucket) {
      bucket.push(node);
    } else {
      byStage.set(node.stage, [node]);
    }
  }
  return [...byStage.entries()]
    .map(([stage, attempts]) => ({
      stage,
      attempts: [...attempts].sort((left, right) => left.attempt - right.attempt),
    }))
    .sort((left, right) => stageRank(left.stage) - stageRank(right.stage));
}

export type DiffLineKind = "file" | "hunk" | "add" | "remove" | "context" | "meta";

export interface DiffLine {
  kind: DiffLineKind;
  text: string;
}

/** 逐行解析统一 Diff；只做着色分类，不重写服务端内容。 */
export function diffLines(diff: string): DiffLine[] {
  const lines = diff.replace(/\r\n/g, "\n").split("\n");
  if (lines.length > 0 && lines[lines.length - 1] === "") {
    lines.pop();
  }
  return lines.map((text) => {
    if (text.startsWith("--- ") || text.startsWith("+++ ")) {
      return { kind: "file", text };
    }
    if (text.startsWith("@@")) {
      return { kind: "hunk", text };
    }
    if (text.startsWith("+")) {
      return { kind: "add", text };
    }
    if (text.startsWith("-")) {
      return { kind: "remove", text };
    }
    if (text.startsWith("\\")) {
      return { kind: "meta", text };
    }
    return { kind: "context", text };
  });
}

export function byteLength(text: string): number {
  return new TextEncoder().encode(text).length;
}

/** 返回客户端可见的第一条原因；服务端仍会重新校验。 */
export function instructionError(text: string): string | null {
  const trimmed = text.trim();
  if (trimmed.length < 8) {
    return "Instruction must be at least 8 characters.";
  }
  if (byteLength(trimmed) > MAX_INSTRUCTION_BYTES) {
    return "Instruction exceeds 8 KiB.";
  }
  return null;
}

export function shortDigest(value: string | null | undefined, length = 12): string {
  if (!value) {
    return "none";
  }
  const hex = value.startsWith("sha256:") ? value.slice("sha256:".length) : value;
  return hex.length <= length ? hex : `${hex.slice(0, length)}…`;
}

/** 比对客户端持有身份与当前 Canvas；非空表示需要重新加载。 */
export function identityDrift(
  view: Pick<CanvasViewV3, "graph_revision" | "bundle_digest">,
  identity: { graph_revision: string; bundle_digest: string | null },
): string | null {
  if (identity.graph_revision !== view.graph_revision) {
    return "graph_revision changed; reload Canvas before acting.";
  }
  if ((identity.bundle_digest ?? null) !== (view.bundle_digest ?? null)) {
    return "bundle_digest changed; reload Canvas before acting.";
  }
  return null;
}

/** 锚点自身携带的身份也必须与视图一致，否则只读展示禁用动作。 */
export function anchorDrift(anchor: CanvasNodeAnchorV3, view: CanvasViewV3): string | null {
  return identityDrift(view, {
    graph_revision: anchor.graph_revision,
    bundle_digest: anchor.bundle_digest,
  });
}

export function baseIdentity(file: CanvasBundleFileV3 | CanvasAnchorFileV3): {
  path: string;
  version: number;
  checksum: string;
} {
  if ("checksum" in file) {
    return { path: file.path, version: file.version, checksum: file.checksum };
  }
  return {
    path: file.path,
    version: file.artifact.version,
    checksum: file.artifact.checksum,
  };
}

export function composeChange(
  file: CanvasBundleFileV3 | CanvasAnchorFileV3,
  diff: string,
): CanvasPatchChangeV3 {
  // 后端 verify_file_claims 比对的是 Artifact 的 version/checksum，不是扁平锚点字段。
  return {
    path: file.path,
    base_version: file.artifact.version,
    base_checksum: file.artifact.checksum,
    diff,
  };
}

export function isCrossFile(
  change: Pick<CanvasPatchChangeV3, "path">,
  anchor: CanvasNodeAnchorV3,
): boolean {
  return !anchor.files.some((file) => file.path === change.path);
}

/** 默认选中：先看失败/中断节点，再看可执行锚点。 */
export function defaultNodeId(view: CanvasViewV3): string | null {
  const broken = view.trajectory.find((node) =>
    ["failed", "timeout", "blocked", "error", "interrupted"].includes(node.execution_status),
  );
  if (broken) {
    return broken.node_id;
  }
  const executable = view.anchors.find((anchor) => anchor.executable);
  if (executable) {
    return executable.node_id;
  }
  return view.trajectory[0]?.node_id ?? view.anchors[0]?.node_id ?? null;
}

export function stageLabel(stage: string): string {
  return stage.replace(/_/g, " ");
}
