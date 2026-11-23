/** Canvas 测试夹具：与服务端 snake_case 契约保持一致的构造器。 */
import type {
  ArtifactRefV3,
  CanvasAnchorFileV3,
  CanvasBundleFileV3,
  CanvasNodeAnchorV3,
  CanvasProjectionV3,
  CanvasStageNodeV3,
  CanvasToolBadgeV3,
  CanvasViewV3,
} from "../api/enterprise";

export const RUN = "acme.widget.flow.a1.run-f1";
export const BUNDLE = "sha256:" + "d".repeat(64);
export const RTL_CHECKSUM = "sha256:" + "c".repeat(64);
export const HELPER_CHECKSUM = "sha256:" + "a".repeat(64);
export const GRAPH = "sha256:" + "e".repeat(64);
export const SPEC_DIGEST = "sha256:" + "b".repeat(64);
export const RTL_PATH = "rtl/fifo.sv";
export const HELPER_PATH = "rtl/helper.sv";

export function artifact(name: string, checksum: string, version = 1): ArtifactRefV3 {
  return {
    run_id: RUN,
    name,
    version,
    filename: `${name}.sv`,
    checksum,
    size_bytes: 64,
    media_type: "text/plain",
    kind: "RTL",
    phase: null,
    created_at: "2026-01-01T00:00:00Z",
    duplicate_of: null,
  };
}

export function tool(state: CanvasToolBadgeV3["state"]): CanvasToolBadgeV3 {
  return {
    state,
    adapter: state === "unbound" ? null : "verilator",
    ecosystem: "open_source",
    note: "",
  };
}

export function bundleFile(path: string, checksum: string): CanvasBundleFileV3 {
  return { path, role: "source", artifact: artifact(path.replace(/\W/g, "_"), checksum) };
}

export function anchorFile(path: string, checksum: string): CanvasAnchorFileV3 {
  return {
    path,
    role: "source",
    artifact: artifact(path.replace(/\W/g, "_"), checksum),
    checksum,
    version: 1,
  };
}

export function projection(overrides: Partial<CanvasProjectionV3> = {}): CanvasProjectionV3 {
  return {
    design: "fifo",
    specification_digest: SPEC_DIGEST,
    structure_status: "declared_only",
    structure_source: "declared",
    topology_parser: null,
    topology_version: null,
    nodes: [
      {
        node_id: "port.din",
        label: "din",
        kind: "port",
        source: "declared",
        direction: "input",
        width: 8,
        note: "",
      },
      {
        node_id: "port.dout",
        label: "dout",
        kind: "port",
        source: "declared",
        direction: "output",
        width: 8,
        note: "",
      },
    ],
    edges: [],
    clocking: "clk rising edge",
    reset_strategy: "synchronous active-high",
    notes: [],
    ...overrides,
  };
}

export function stageNode(overrides: Partial<CanvasStageNodeV3> = {}): CanvasStageNodeV3 {
  return {
    node_id: "visible.1",
    stage: "visible",
    attempt: 1,
    execution_status: "failed",
    modified: false,
    graph_revision: GRAPH,
    bundle_digest: BUNDLE,
    rtl_checksum: RTL_CHECKSUM,
    reason_code: null,
    artifacts: [],
    evidence: [],
    source_locations: [],
    tool: tool("unbound"),
    note: "",
    ...overrides,
  };
}

export function anchor(overrides: Partial<CanvasNodeAnchorV3> = {}): CanvasNodeAnchorV3 {
  return {
    anchor_id: "anchor-fifo-lint",
    tenant: "acme",
    project: "widget",
    workspace: "flow",
    owner: "user:alice",
    design_id: "fifo",
    run_id: RUN,
    node_id: "lint.1",
    stage: "lint",
    attempt: 1,
    graph_revision: GRAPH,
    bundle_digest: BUNDLE,
    rtl_checksum: RTL_CHECKSUM,
    files: [anchorFile(RTL_PATH, RTL_CHECKSUM)],
    source_locations: [],
    logs: [],
    evidence: [],
    signals: [],
    assertions: [],
    signal_source: "none",
    assertion_source: "none",
    execution_status: "failed",
    executable: true,
    reason: "",
    ...overrides,
  };
}

export function view(overrides: Partial<CanvasViewV3> = {}): CanvasViewV3 {
  return {
    run_id: RUN,
    design: "fifo",
    graph_revision: GRAPH,
    bundle_digest: BUNDLE,
    rtl_checksum: RTL_CHECKSUM,
    specification_digest: SPEC_DIGEST,
    files: [bundleFile(RTL_PATH, RTL_CHECKSUM), bundleFile(HELPER_PATH, HELPER_CHECKSUM)],
    structure: projection(),
    trajectory: [stageNode()],
    edges: [],
    anchors: [anchor()],
    notes: [],
    ...overrides,
  };
}
