/**
 * RTL Canvas 组件契约（F 批）：只做展示与调用，不伪造身份或结论。
 *
 * 覆盖：缺 parser 不画拓扑、历史失败与 modified 分离、idle 不显示 passed、
 * 规格锚点禁用局部动作、锚点漂移禁用动作、跨文件必须显式声明、
 * 确认后明确“未启动执行”。
 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type {
  CanvasConfirmRequestBodyV3,
  CanvasConfirmViewV3,
  CanvasProposalDetailViewV3,
  CanvasProposalRequestBodyV3,
  CanvasRerunPlanV3,
  EnterpriseClient,
} from "../../api/enterprise";
import {
  BUNDLE,
  GRAPH,
  HELPER_CHECKSUM,
  HELPER_PATH,
  RUN,
  RTL_CHECKSUM,
  RTL_PATH,
  anchor,
  projection,
  stageNode,
  view,
} from "../../test/canvasFixtures";
import { AnchorPanel } from "./AnchorPanel";
import { PlanSummary } from "./PlanSummary";
import { ProposalPanel } from "./ProposalPanel";
import { RtlCanvasPanel } from "./RtlCanvasPanel";
import { StructureView } from "./StructureView";
import { TrajectoryView } from "./TrajectoryView";

const PROPOSAL_ID = "0123456789abcdef0123456789abcdef";
const PATCH_CHECKSUM = "sha256:" + "2".repeat(64);
const MANIFEST_CHECKSUM = "sha256:" + "3".repeat(64);

function rerunPlan(): CanvasRerunPlanV3 {
  return {
    mode: "new_run",
    entry: "design",
    source_node: "lint.1",
    required_stages: ["design", "lint", "visible", "hidden"],
    reused_stages: ["spec"],
    invalidated_stages: [],
    evidence_reused: [],
    requires_confirmation: true,
    reason: "Local patch changed RTL: rerun must start from design.",
    notes: [],
  };
}

function proposalView(body: CanvasProposalRequestBodyV3): CanvasProposalDetailViewV3 {
  return {
    proposal_id: PROPOSAL_ID,
    base_run_id: RUN,
    node_id: body.node_id,
    stage: "lint",
    attempt: 1,
    graph_revision: body.graph_revision,
    bundle_digest: body.bundle_digest,
    instruction_checksum: "sha256:" + "1".repeat(64),
    patch_checksum: PATCH_CHECKSUM,
    status: "proposed",
    patch_uri: "artifact://run/patch",
    created_by: "user:alice",
    created_at: "2026-01-01T00:00:00Z",
    confirmed_by: null,
    confirmed_at: null,
    instruction: body.instruction,
    changes: body.changes,
    cross_file: body.cross_file,
    cross_file_paths: body.changes.filter((change) => change.path !== RTL_PATH).map((change) => change.path),
    approval_required: true,
    executable: true,
    checksum: PATCH_CHECKSUM,
    notes: [],
  };
}

function confirmView(): CanvasConfirmViewV3 {
  return {
    plan: rerunPlan(),
    execution_started: false,
    note: "Confirmation archives the patch, plan and reproduction manifest; submit a new run to execute.",
    proposal_id: PROPOSAL_ID,
    status: "confirmed",
    manifest: {
      schema_version: 1,
      base_run_id: RUN,
      design: "fifo",
      specification_digest: null,
      base_bundle_digest: BUNDLE,
      base_rtl_checksum: RTL_CHECKSUM,
      proposal_id: PROPOSAL_ID,
      proposal_checksum: PATCH_CHECKSUM,
      entry: "design",
      required_stages: ["design", "lint", "visible", "hidden"],
      reused_evidence: [],
      options_digest: null,
      isolation: "unknown",
      tool_changes: false,
      resource_changes: false,
      checksum: MANIFEST_CHECKSUM,
    },
  };
}

describe("StructureView", () => {
  it("缺 parser 时只列声明端口并明确 topology unknown", () => {
    render(<StructureView projection={projection()} />);

    expect(screen.getByText("declared only")).toBeTruthy();
    expect(screen.getByText(/unknown — needs an approved/)).toBeTruthy();
    expect(screen.getByText("din")).toBeTruthy();
    expect(screen.getByText("dout")).toBeTruthy();
    expect(screen.queryByText("Connections")).toBeNull();
    expect(screen.getByText(/No approved connection data/)).toBeTruthy();
  });

  it("verified 拓扑只做展示，连线不可执行", () => {
    const model = projection({
      structure_status: "verified",
      structure_source: "tool",
      topology_parser: "verilator-xml",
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

    render(<StructureView projection={model} />);

    expect(screen.getByText("verified topology")).toBeTruthy();
    expect(screen.getByText("verilator-xml")).toBeTruthy();
    expect(screen.getByText("Connections")).toBeTruthy();
    expect(screen.getByText(/display only/)).toBeTruthy();
  });
});

describe("TrajectoryView", () => {
  it("保留失败轮次，modified 独立，idle 显示 not run", () => {
    render(
      <TrajectoryView
        nodes={[
          stageNode({ node_id: "visible.1", attempt: 1, execution_status: "failed", modified: true }),
          stageNode({ node_id: "visible.2", attempt: 2, execution_status: "passed" }),
          stageNode({
            node_id: "hidden.0",
            stage: "hidden",
            attempt: 0,
            execution_status: "idle",
          }),
        ]}
        edges={[
          { edge_id: "e1", source_node: "visible.1", target_node: "visible.2", kind: "retry" },
        ]}
        selectedNodeId="visible.1"
        onSelectNode={() => undefined}
      />,
    );

    expect(screen.getByText("visible.1")).toBeTruthy();
    expect(screen.getByText("failed")).toBeTruthy();
    expect(screen.getByText("passed")).toBeTruthy();
    expect(screen.getByText("modified")).toBeTruthy();
    expect(screen.getByText("not run")).toBeTruthy();
    expect(screen.getAllByText("tool unbound").length).toBeGreaterThan(0);
    expect(screen.getByText("Repairs & retries")).toBeTruthy();
  });
});

describe("AnchorPanel", () => {
  it("可执行锚点带真实文件，点击联动局部改进", () => {
    const onRefine = vi.fn();
    const onPlanRerun = vi.fn();
    render(<AnchorPanel anchor={anchor()} view={view()} onRefine={onRefine} onPlanRerun={onPlanRerun} />);

    const refine = screen.getByRole("button", { name: "Refine locally" }) as HTMLButtonElement;
    expect(refine.disabled).toBe(false);
    fireEvent.click(refine);
    expect(onRefine).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole("button", { name: "Plan rerun from node" }));
    expect(onPlanRerun).toHaveBeenCalledTimes(1);

    expect(screen.getByText(RTL_PATH)).toBeTruthy();
    expect(screen.getByText(/None with an approved source/)).toBeTruthy();
  });

  it("规格锚点与漂移锚点都不提供局部动作", () => {
    const { rerender } = render(
      <AnchorPanel
        anchor={anchor({
          node_id: "spec.1",
          stage: "spec",
          executable: false,
          files: [],
          reason: "Specification nodes have no RTL action; start a new run.",
        })}
        view={view()}
        onRefine={() => undefined}
        onPlanRerun={() => undefined}
      />,
    );

    const refine = screen.getByRole("button", { name: "Refine locally" }) as HTMLButtonElement;
    expect(refine.disabled).toBe(true);
    expect(screen.getByText(/start a new run/)).toBeTruthy();

    rerender(
      <AnchorPanel
        anchor={anchor({ graph_revision: "sha256:" + "0".repeat(64) })}
        view={view()}
        onRefine={() => undefined}
        onPlanRerun={() => undefined}
      />,
    );
    expect(screen.getByText("stale anchor")).toBeTruthy();
    expect((screen.getByRole("button", { name: "Refine locally" }) as HTMLButtonElement).disabled)
      .toBe(true);
    expect(
      (screen.getByRole("button", { name: "Plan rerun from node" }) as HTMLButtonElement).disabled,
    ).toBe(true);
  });
});

describe("ProposalPanel", () => {
  it("跨文件必须先声明；确认后只归档并提示未启动执行", async () => {
    const createCalls: CanvasProposalRequestBodyV3[] = [];
    const confirmCalls: CanvasConfirmRequestBodyV3[] = [];
    const createProposal = async (body: CanvasProposalRequestBodyV3) => {
      createCalls.push(body);
      return proposalView(body);
    };
    const confirmProposal = async (_id: string, body: CanvasConfirmRequestBodyV3) => {
      confirmCalls.push(body);
      return confirmView();
    };

    render(
      <ProposalPanel
        view={view()}
        anchor={anchor()}
        createProposal={createProposal}
        confirmProposal={confirmProposal}
      />,
    );

    expect((screen.getByRole("button", { name: "Propose patch" }) as HTMLButtonElement).disabled)
      .toBe(true);

    fireEvent.change(screen.getByRole("textbox", { name: /Instruction/ }), {
      target: { value: "fix fifo helper pointer wrap" },
    });
    fireEvent.change(screen.getByRole("combobox"), { target: { value: HELPER_PATH } });
    fireEvent.change(screen.getByRole("textbox", { name: /Unified diff/ }), {
      target: {
        value: "--- a/rtl/helper.sv\n+++ b/rtl/helper.sv\n@@ -1,1 +1,1 @@\n-a\n+b\n",
      },
    });

    fireEvent.click(screen.getByRole("button", { name: "Add file change" }));
    expect(screen.getByText(/outside the anchor/)).toBeTruthy();

    fireEvent.click(screen.getByRole("checkbox", { name: /cross-file/ }));
    fireEvent.click(screen.getByRole("button", { name: "Add file change" }));

    expect(screen.getAllByText(HELPER_PATH).length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole("button", { name: "Propose patch" }));

    await waitFor(() => expect(createCalls).toHaveLength(1));
    const created = createCalls[0];
    expect(created?.cross_file).toBe(true);
    expect(created?.changes[0]?.path).toBe(HELPER_PATH);
    expect(created?.changes[0]?.base_checksum).toBe(HELPER_CHECKSUM);
    expect(created?.graph_revision).toBe(GRAPH);

    await screen.findByText("proposed");
    fireEvent.click(screen.getByRole("button", { name: "Confirm patch and archive plan" }));

    await screen.findByText("patch confirmed");
    expect(confirmCalls).toHaveLength(1);
    expect(confirmCalls[0]?.graph_revision).toBe(GRAPH);
    expect(confirmCalls[0]?.bundle_digest).toBe(BUNDLE);
    expect(screen.getAllByText(/no execution started/).length).toBeGreaterThan(0);
  });

  it("未声明的跨文件变更不能提交", () => {
    const createCalls: CanvasProposalRequestBodyV3[] = [];
    render(
      <ProposalPanel
        view={view()}
        anchor={anchor()}
        createProposal={async (body) => {
          createCalls.push(body);
          return proposalView(body);
        }}
        confirmProposal={async () => confirmView()}
      />,
    );

    fireEvent.change(screen.getByRole("textbox", { name: /Instruction/ }), {
      target: { value: "fix fifo helper pointer wrap" },
    });
    fireEvent.change(screen.getByRole("combobox"), { target: { value: HELPER_PATH } });
    fireEvent.change(screen.getByRole("textbox", { name: /Unified diff/ }), {
      target: {
        value: "--- a/rtl/helper.sv\n+++ b/rtl/helper.sv\n@@ -1,1 +1,1 @@\n-a\n+b\n",
      },
    });
    fireEvent.click(screen.getByRole("button", { name: "Add file change" }));
    fireEvent.click(screen.getByRole("button", { name: "Propose patch" }));

    expect(createCalls).toHaveLength(0);
    expect(screen.getByText(/outside the anchor/)).toBeTruthy();
  });
});

describe("PlanSummary and container", () => {
  it("计划明确显示未启动执行", () => {
    render(
      <PlanSummary
        view={{ plan: rerunPlan(), execution_started: false, note: "No execution started." }}
      />,
    );

    expect(screen.getByText("entry: design")).toBeTruthy();
    expect(screen.getByText("no execution started")).toBeTruthy();
    expect(screen.getByText("confirmation required")).toBeTruthy();
  });

  it("容器只通过 client.canvas 读取视图", async () => {
    const client = { canvas: async () => view() } as unknown as EnterpriseClient;
    render(
      <RtlCanvasPanel
        client={client}
        space={{ tenant: "acme", project: "widget", workspace: "flow" }}
        runId={RUN}
      />,
    );

    expect(await screen.findByText("Structure")).toBeTruthy();
    expect(screen.getByText("Trajectory")).toBeTruthy();
    expect(screen.getByText("Enterprise canvas (read-only)")).toBeTruthy();
  });
});
