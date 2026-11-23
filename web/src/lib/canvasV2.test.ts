/**
 * v2 只读画布投影契约：PENDING 不得变 PASSED、没有 parser 就不画拓扑、
 * 旧报告单 RTL 引用必须仍可点开、锚点一律不可执行。
 */
import { describe, expect, it } from "vitest";

import type { ArtifactRef, DesignSpec, StageResult, WorkflowReport } from "../api/types";
import {
  buildV2Anchors,
  buildV2Projection,
  buildV2Trajectory,
  parseDesignSpec,
} from "./canvasV2";

const RUN_ID = "v2-20260101T000000Z-abcdef12";

function ref(name: string, overrides: Partial<ArtifactRef> = {}): ArtifactRef {
  return {
    run_id: RUN_ID,
    name,
    version: 1,
    filename: `${name}.json`,
    checksum: `sha256:${name.padEnd(64, "0").slice(0, 64)}`,
    size_bytes: 10,
    media_type: "application/json",
    kind: "RTL",
    phase: null,
    created_at: "2026-01-01T00:00:00Z",
    duplicate_of: null,
    ...overrides,
  };
}

function stage(overrides: Partial<StageResult> = {}): StageResult {
  return {
    stage: "design",
    status: "PASSED",
    attempt: 0,
    rtl_checksum: null,
    reason_code: null,
    artifacts: [],
    simulation: null,
    formal_tasks: [],
    eda: null,
    ...overrides,
  } as StageResult;
}

const SPEC: DesignSpec = {
  design: "fifo",
  title: "Sync FIFO",
  version: 2,
  parameters: { DATA_WIDTH: 8, DEPTH: 16 },
  ports: [
    { name: "clk", direction: "input", width: 1 },
    { name: "dout", direction: "output", width: 8, description: "registered output" },
  ],
  functional_requirements: [{ id: "F1", statement: "write when not full", source: "user" }],
  corner_cases: [{ id: "C1", condition: "empty", expected: "read ignored" }],
  reset_strategy: "sync active-high",
  clocking: "single clock",
};

function report(overrides: Partial<WorkflowReport> = {}): WorkflowReport {
  return {
    schema_version: 2,
    run_id: RUN_ID,
    design: "fifo",
    status: "PASSED",
    simulation_status: "PASSED",
    signoff: false,
    options: {},
    request: ref("request"),
    specification: ref("spec"),
    rtl: null,
    dependency_manifest: null,
    stages: [],
    ...overrides,
  } as unknown as WorkflowReport;
}

describe("parseDesignSpec", () => {
  it("accepts a well-formed specification", () => {
    const parsed = parseDesignSpec(SPEC);
    expect(parsed?.ports.map((port) => port.name)).toEqual(["clk", "dout"]);
    expect(parsed?.version).toBe(2);
  });

  it("returns null when no port can be verified", () => {
    expect(parseDesignSpec({ design: "fifo", ports: [] })).toBeNull();
    expect(parseDesignSpec({ design: "fifo" })).toBeNull();
    expect(parseDesignSpec(null)).toBeNull();
  });

  it("drops ports with an unknown direction or non-positive width", () => {
    const parsed = parseDesignSpec({
      design: "fifo",
      ports: [
        { name: "clk", direction: "input", width: 1 },
        { name: "bad", direction: "sideways", width: 1 },
        { name: "zero", direction: "input", width: 0 },
      ],
    });
    expect(parsed?.ports.map((port) => port.name)).toEqual(["clk"]);
  });
});

describe("buildV2Projection", () => {
  it("draws declared ports only and never invents wiring", () => {
    const projection = buildV2Projection("fifo", SPEC);
    expect(projection.structure_status).toBe("declared_only");
    expect(projection.edges).toEqual([]);
    expect(projection.topology_parser).toBeNull();
    expect(projection.nodes.filter((node) => node.kind === "port")).toHaveLength(2);
    expect(projection.notes.join(" ")).toContain("never used to guess topology");
  });

  it("reports unsupported structure without a specification", () => {
    const projection = buildV2Projection("fifo", null);
    expect(projection.structure_status).toBe("unsupported");
    expect(projection.nodes).toHaveLength(1);
    expect(projection.nodes[0]?.node_id).toBe("design:fifo");
  });
});

describe("buildV2Trajectory", () => {
  it("maps PENDING to not run, never to passed", () => {
    const nodes = buildV2Trajectory(
      report({ stages: [stage({ stage: "mutation", status: "PENDING", rtl_checksum: null })] }),
    );
    expect(nodes[0]?.execution_status).toBe("idle");
    expect(nodes[0]?.tool.state).toBe("unbound");
  });

  it("keeps the reason code and the rtl checksum of each attempt", () => {
    const nodes = buildV2Trajectory(
      report({
        stages: [
          stage({
            stage: "visible",
            status: "FAILED",
            attempt: 2,
            rtl_checksum: "sha256:abc",
            reason_code: "SIM_FAILED",
            simulation: { suite: "visible" } as never,
          }),
        ],
      }),
    );
    expect(nodes[0]?.execution_status).toBe("failed");
    expect(nodes[0]?.attempt).toBe(2);
    expect(nodes[0]?.rtl_checksum).toBe("sha256:abc");
    expect(nodes[0]?.reason_code).toBe("SIM_FAILED");
    expect(nodes[0]?.tool).toMatchObject({ state: "executed", adapter: "cocotb" });
  });

  it("uses the run id as graph revision when there is no bundle digest", () => {
    const nodes = buildV2Trajectory(report({ stages: [stage()] }));
    expect(nodes[0]?.graph_revision).toBe(RUN_ID);
    expect(nodes[0]?.bundle_digest).toBeNull();
  });
});

describe("buildV2Anchors", () => {
  const rtl = ref("fifo_v2_rtl", {
    filename: "fifo.sv",
    checksum: `sha256:${"a".repeat(64)}`,
  });

  it("is read only and points at the enterprise console", () => {
    const reportView = report({ stages: [stage({ rtl_checksum: rtl.checksum })] });
    const anchors = buildV2Anchors(reportView, buildV2Trajectory(reportView));
    expect(anchors).toHaveLength(1);
    expect(anchors[0]?.executable).toBe(false);
    expect(anchors[0]?.reason).toMatch(/enterprise/i);
    expect(anchors[0]?.anchor_id).toBe("v2:design.0");
  });

  it("exposes bundle files when the report has a bundle", () => {
    const reportView = report({
      rtl_bundle: {
        schema_version: 1,
        digest: "digest-1",
        top: "fifo",
        entry_file: "fifo.sv",
        files: [{ path: "fifo.sv", role: "source", artifact: rtl }],
        include_dirs: [],
        parameters: {},
      },
      stages: [stage({ rtl_checksum: rtl.checksum })],
    });
    const anchors = buildV2Anchors(reportView, buildV2Trajectory(reportView));
    expect(anchors[0]?.files.map((file) => file.path)).toEqual(["fifo.sv"]);
    expect(anchors[0]?.bundle_digest).toBe("digest-1");
  });

  it("falls back to the single legacy rtl reference by filename", () => {
    const reportView = report({
      rtl,
      stages: [stage({ stage: "visible", rtl_checksum: rtl.checksum })],
    });
    const anchors = buildV2Anchors(reportView, buildV2Trajectory(reportView));
    expect(anchors[0]?.files.map((file) => file.path)).toEqual(["fifo.sv"]);
    expect(anchors[0]?.files[0]?.checksum).toBe(rtl.checksum);
  });

  it("lists no files for a stage without an rtl checksum", () => {
    const reportView = report({
      rtl,
      stages: [stage({ stage: "spec", rtl_checksum: null, status: "PASSED" })],
    });
    const anchors = buildV2Anchors(reportView, buildV2Trajectory(reportView));
    expect(anchors[0]?.files).toEqual([]);
  });
});
