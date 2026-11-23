/**
 * Canvas 展示规则（F 批）纯函数契约。
 *
 * 重点：idle 不能显示 passed、modified 与 execution 独立、缺 parser 不造拓扑、
 * 身份漂移必须被识别（前端提前禁用，服务端仍会 409）。
 */
import { describe, expect, it } from "vitest";

import {
  HELPER_PATH,
  HELPER_CHECKSUM,
  RTL_CHECKSUM,
  RTL_PATH,
  anchor,
  anchorFile,
  bundleFile,
  projection,
  stageNode,
  tool,
  view,
} from "../test/canvasFixtures";
import {
  anchorDrift,
  composeChange,
  defaultNodeId,
  diffLines,
  executionLabel,
  executionTone,
  hasTopology,
  identityDrift,
  instructionError,
  isCrossFile,
  portsByDirection,
  shortDigest,
  structureStatusLabel,
  structureStatusTone,
  toolStateLabel,
  toolStateTone,
  trajectoryLanes,
} from "./canvas";

describe("execution status", () => {
  it("idle 显示 not run，绝不显示 passed", () => {
    expect(executionLabel("idle")).toBe("not run");
    expect(executionTone("idle")).toBe("muted");
    expect(executionTone("passed")).toBe("ok");
    expect(executionTone("failed")).toBe("bad");
    expect(executionLabel("not_installed")).toBe("not installed");
  });

  it("工具执行状态不暗示 PASS", () => {
    expect(toolStateLabel(tool("unbound"))).toBe("tool unbound");
    expect(toolStateLabel(tool("selected"))).toBe("selected, not executed");
    expect(toolStateLabel(tool("executed"))).toBe("tool executed");
    expect(toolStateLabel(tool("fallback"))).toBe("tool fallback");
    expect(toolStateTone(tool("executed"))).not.toBe("ok");
  });
});

describe("structure projection", () => {
  it("端口按方向分组；声明状态没有拓扑", () => {
    const model = projection();
    const groups = portsByDirection(model);

    expect(groups.input.map((node) => node.label)).toEqual(["din"]);
    expect(groups.output.map((node) => node.label)).toEqual(["dout"]);
    expect(groups.inout).toEqual([]);
    expect(hasTopology(model)).toBe(false);
    expect(structureStatusLabel("declared_only")).toBe("declared only");
    expect(structureStatusTone("verified")).toBe("ok");
  });

  it("只有 verified 且有连线时才算拓扑", () => {
    const model = projection({
      structure_status: "verified",
      structure_source: "tool",
      nodes: [
        ...projection().nodes,
        {
          node_id: "u_sync",
          label: "u_sync",
          kind: "instance",
          source: "tool",
          direction: null,
          width: null,
          note: "",
        },
      ],
      edges: [
        {
          edge_id: "c1",
          source_node: "port.din",
          target_node: "u_sync",
          label: "din",
          source: "tool",
          executable: false,
        },
      ],
    });

    expect(hasTopology(model)).toBe(true);
    expect(hasTopology({ ...model, edges: [] })).toBe(false);
  });
});

describe("trajectory lanes", () => {
  it("按阶段顺序与 attempt 升序，失败的旧轮次保留", () => {
    const nodes = [
      stageNode({ node_id: "visible.2", attempt: 2, execution_status: "passed" }),
      stageNode({ node_id: "lint.1", stage: "lint", attempt: 1 }),
      stageNode({ node_id: "visible.1", attempt: 1, execution_status: "failed", modified: true }),
    ];

    const lanes = trajectoryLanes(nodes);

    expect(lanes.map((lane) => lane.stage)).toEqual(["lint", "visible"]);
    expect(lanes[1]?.attempts.map((node) => node.node_id)).toEqual(["visible.1", "visible.2"]);
    expect(lanes[1]?.attempts[0]?.execution_status).toBe("failed");
    expect(lanes[1]?.attempts[0]?.modified).toBe(true);
  });
});

describe("diff and instruction", () => {
  it("逐行分类统一 Diff", () => {
    const lines = diffLines(
      "--- a/rtl/fifo.sv\n+++ b/rtl/fifo.sv\n@@ -1,1 +1,1 @@\n"
        + "-assign x = 0;\n+assign x = 1;\n context\n\\ No newline\n",
    );

    expect(lines.map((line) => line.kind)).toEqual([
      "file",
      "file",
      "hunk",
      "remove",
      "add",
      "context",
      "meta",
    ]);
  });

  it("指令长度与 8 KiB 上限", () => {
    expect(instructionError("short")).toContain("8 characters");
    expect(instructionError("x".repeat(8193))).toBe("Instruction exceeds 8 KiB.");
    expect(instructionError("  fix fifo pointer  ")).toBeNull();
  });
});

describe("identity and change composition", () => {
  it("graph/bundle 漂移可识别，锚点漂移同样", () => {
    const model = view();

    expect(identityDrift(model, { graph_revision: model.graph_revision, bundle_digest: model.bundle_digest }))
      .toBeNull();
    expect(
      identityDrift(model, {
        graph_revision: "sha256:" + "0".repeat(64),
        bundle_digest: model.bundle_digest,
      }),
    ).toContain("graph_revision");
    expect(identityDrift(model, { graph_revision: model.graph_revision, bundle_digest: null }))
      .toContain("bundle_digest");
    expect(anchorDrift(anchor({ bundle_digest: null }), model)).toContain("bundle_digest");
  });

  it("从锚点或工程文件组合 base 身份", () => {
    const fromAnchor = composeChange(anchorFile(RTL_PATH, RTL_CHECKSUM), "--- a\n+++ b\n@@\n");
    const fromBundle = composeChange(bundleFile(HELPER_PATH, HELPER_CHECKSUM), "diff");

    expect(fromAnchor.path).toBe(RTL_PATH);
    expect(fromAnchor.base_version).toBe(1);
    expect(fromAnchor.base_checksum).toBe(RTL_CHECKSUM);
    expect(fromBundle.base_checksum).toBe(HELPER_CHECKSUM);
  });

  it("锚点外的文件必须显式跨文件", () => {
    expect(isCrossFile({ path: RTL_PATH }, anchor())).toBe(false);
    expect(isCrossFile({ path: HELPER_PATH }, anchor())).toBe(true);
  });

  it("默认选中失败节点，其次可执行锚点", () => {
    expect(defaultNodeId(view())).toBe("visible.1");
    const passing = view({
      trajectory: [stageNode({ execution_status: "passed" })],
      anchors: [anchor({ node_id: "visible.1" })],
    });
    expect(defaultNodeId(passing)).toBe("visible.1");
  });

  it("短摘要不泄露完整 checksum", () => {
    expect(shortDigest(RTL_CHECKSUM)).toBe(`${"c".repeat(12)}…`);
    expect(shortDigest(null)).toBe("none");
  });
});
