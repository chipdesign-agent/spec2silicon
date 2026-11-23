/**
 * v2 只读画布投影：把归档报告翻译成 Canvas 展示结构。
 *
 * 与 v3 投影的边界一致：
 * - 结构只来自归档 Specification 的端口声明（``declared_only``），没有 parser 就不画实例/连线；
 * - 轨迹直接来自报告的 stage 结果，``PENDING`` 显示为 not run，绝不翻译成 PASSED；
 * - 锚点 ``executable`` 恒为 false：v2 控制台不提供局部改进，动作明确指向企业控制台。
 */
import type {
  CanvasAnchorFileV3,
  CanvasExecutionStatusV3,
  CanvasNodeAnchorV3,
  CanvasProjectionV3,
  CanvasSourceLocationV3,
  CanvasStageNodeV3,
  CanvasStructuralNodeV3,
  CanvasToolBadgeV3,
} from "../api/enterprise";
import type {
  ArtifactRef,
  DesignSpec,
  SourceLocation,
  StageResult,
  StageStatus,
  WorkflowReport,
} from "../api/types";

const STAGE_STATUS: Record<StageStatus, CanvasExecutionStatusV3> = {
  PENDING: "idle",
  RUNNING: "running",
  PASSED: "passed",
  FAILED: "failed",
  BLOCKED: "blocked",
  NOT_INSTALLED: "not_installed",
  LICENSE_UNAVAILABLE: "license_unavailable",
  UNSUPPORTED: "unsupported",
  ERROR: "error",
  TIMEOUT: "timeout",
  INTERRUPTED: "interrupted",
};

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function toRef(ref: ArtifactRef): ArtifactRef {
  return {
    run_id: ref.run_id,
    name: ref.name,
    version: ref.version,
    filename: ref.filename,
    checksum: ref.checksum,
    size_bytes: ref.size_bytes,
    media_type: ref.media_type,
    kind: ref.kind,
    phase: ref.phase,
    created_at: ref.created_at,
    duplicate_of: ref.duplicate_of,
  };
}

function toLocation(location: SourceLocation): CanvasSourceLocationV3 {
  return {
    tool: location.tool,
    path: location.path,
    line: location.line,
    column: location.column,
    severity: location.severity,
    bundle_digest: location.bundle_digest,
    artifact: toRef(location.artifact),
    evidence: toRef(location.evidence),
  };
}

/** 只接受可核对形状的 Specification；其余返回 null，不按端口名猜结构。 */
export function parseDesignSpec(value: unknown): DesignSpec | null {
  if (!isRecord(value) || typeof value.design !== "string") {
    return null;
  }
  const ports = Array.isArray(value.ports)
    ? value.ports.filter(
        (port): port is DesignSpec["ports"][number] =>
          isRecord(port) &&
          typeof port.name === "string" &&
          port.name.length > 0 &&
          (port.direction === "input" || port.direction === "output" || port.direction === "inout") &&
          Number.isSafeInteger(port.width) &&
          (port.width as number) > 0,
      )
    : [];
  const requirements = Array.isArray(value.functional_requirements)
    ? value.functional_requirements.filter(
        (item): item is DesignSpec["functional_requirements"][number] =>
          isRecord(item) && typeof item.id === "string" && typeof item.statement === "string",
      ).map((item) => ({
        id: item.id,
        statement: item.statement,
        source: (item.source === "user" || item.source === "golden" || item.source === "derived"
          ? item.source
          : "derived") as "user" | "golden" | "derived",
      }))
    : [];
  const corners = Array.isArray(value.corner_cases)
    ? value.corner_cases.filter(
        (item): item is DesignSpec["corner_cases"][number] =>
          isRecord(item) && typeof item.id === "string" && typeof item.condition === "string"
          && typeof item.expected === "string",
      )
    : [];
  if (ports.length === 0) {
    return null;
  }
  return {
    design: value.design as DesignSpec["design"],
    title: typeof value.title === "string" && value.title.length > 0 ? value.title : value.design,
    version: Number.isSafeInteger(value.version) && (value.version as number) > 0
      ? (value.version as number)
      : 1,
    parameters: isRecord(value.parameters)
      ? Object.fromEntries(
          Object.entries(value.parameters).filter(
            (entry): entry is [string, number | string] =>
              typeof entry[1] === "number" || typeof entry[1] === "string",
          ),
        )
      : {},
    ports,
    functional_requirements: requirements,
    corner_cases: corners,
    reset_strategy: typeof value.reset_strategy === "string" ? value.reset_strategy : "",
    clocking: typeof value.clocking === "string" ? value.clocking : "",
  };
}

export function buildV2Projection(design: string, spec: DesignSpec | null): CanvasProjectionV3 {
  const nodes: CanvasStructuralNodeV3[] = [
    {
      node_id: `design:${design}`,
      label: spec?.title || design,
      kind: "design",
      source: "declared",
      direction: null,
      width: null,
      note: spec ? `specification v${spec.version}` : "specification unavailable",
    },
  ];
  for (const port of spec?.ports ?? []) {
    nodes.push({
      node_id: `port:${port.name}`,
      label: port.name,
      kind: "port",
      source: "declared",
      direction: port.direction,
      width: port.width,
      note: port.description ?? "",
    });
  }
  return {
    design,
    specification_digest: null,
    structure_status: spec ? "declared_only" : "unsupported",
    structure_source: spec ? "declared" : "unknown",
    topology_parser: null,
    topology_version: null,
    nodes,
    edges: [],
    clocking: spec?.clocking ?? "",
    reset_strategy: spec?.reset_strategy ?? "",
    notes: [
      "Read-only projection built in the browser from the archived specification.",
      spec
        ? "Submodules, domains and wiring are not drawn: the v2 report has no approved parser output, and names are never used to guess topology."
        : "No readable specification: ports are not shown. Nothing is inferred from signal names.",
    ],
  };
}

function toolBadge(stage: StageResult): CanvasToolBadgeV3 {
  if (stage.eda) {
    return { state: "executed", adapter: stage.eda.kind, ecosystem: null, note: "evidence archived in the report" };
  }
  if (stage.simulation) {
    return { state: "executed", adapter: "cocotb", ecosystem: null, note: "results.xml archived" };
  }
  return { state: "unbound", adapter: null, ecosystem: null, note: "no tool evidence recorded for this stage" };
}

export function buildV2Trajectory(report: WorkflowReport | null): CanvasStageNodeV3[] {
  if (!report) {
    return [];
  }
  return report.stages.map((stage) => ({
    node_id: `${stage.stage}.${stage.attempt}`,
    stage: stage.stage,
    attempt: stage.attempt,
    execution_status: STAGE_STATUS[stage.status],
    modified: false,
    graph_revision: report.rtl_bundle?.digest ?? report.run_id,
    bundle_digest: stage.bundle_digest ?? report.rtl_bundle?.digest ?? null,
    rtl_checksum: stage.rtl_checksum,
    reason_code: stage.reason_code,
    artifacts: stage.artifacts.map(toRef),
    evidence: stage.artifacts.map(toRef),
    source_locations: (stage.source_locations ?? []).map(toLocation),
    tool: toolBadge(stage),
    note: stage.reason_code ?? "",
  }));
}

function anchorFiles(report: WorkflowReport | null): CanvasAnchorFileV3[] {
  const files = report?.rtl_bundle?.files ?? [];
  if (files.length > 0) {
    return files.map((file) => ({
      path: file.path,
      role: file.role,
      artifact: toRef(file.artifact),
      checksum: file.artifact.checksum,
      version: file.artifact.version,
    }));
  }
  // 旧报告只有单个 RTL 引用：把它作为唯一候选文件；RTL 页签按同名字符串打开。
  if (!report?.rtl) {
    return [];
  }
  return [
    {
      path: report.rtl.filename,
      role: "source",
      artifact: toRef(report.rtl),
      checksum: report.rtl.checksum,
      version: report.rtl.version,
    },
  ];
}

export function buildV2Anchors(
  report: WorkflowReport | null,
  trajectory: readonly CanvasStageNodeV3[],
): CanvasNodeAnchorV3[] {
  if (!report) {
    return [];
  }
  const files = anchorFiles(report);
  return trajectory.map((node) => ({
    anchor_id: `v2:${node.node_id}`,
    tenant: "",
    project: null,
    workspace: null,
    owner: null,
    design_id: report.design,
    run_id: report.run_id,
    node_id: node.node_id,
    stage: node.stage,
    attempt: node.attempt,
    graph_revision: node.graph_revision,
    bundle_digest: node.bundle_digest,
    rtl_checksum: node.rtl_checksum,
    // 有 rtl_checksum 的节点列出本次候选 RTL；这不表示该 stage 拥有文件版本。
    files: node.rtl_checksum !== null ? files : [],
    source_locations: node.source_locations,
    logs: node.artifacts.filter((ref) => ref.kind === "LOG"),
    evidence: node.artifacts,
    signals: [],
    assertions: [],
    signal_source: "none",
    assertion_source: "none",
    execution_status: node.execution_status,
    executable: false,
    reason: "Read-only v2 canvas: local refinement and rerun plans require the enterprise (v3) workspace console.",
  }));
}
