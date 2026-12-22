/**
 * 工作台派生逻辑：用途与分区必须完全由服务端阶段清单推导。
 *
 * 这里钉住的是一条可信度约束——界面上出现的每一个「跑什么」都要能回溯到
 * profile.stages 里的真实 kind；未登记的 kind 必须被原样列出来，
 * 既不能凭空生成一个按钮，也不能悄悄吞掉后端多出来的能力。
 */
import { describe, expect, it } from "vitest";

import {
  PURPOSE_LABEL_KEYS,
  classifyProfiles,
  profileGroup,
  profileKey,
  profilePurposes,
  purposeForKind,
  submissionBlocker,
} from "./workbench";

function profile(workflowId: string, version: number, kinds: readonly string[]) {
  return {
    workflow_id: workflowId,
    version,
    stages: kinds.map((kind, index) => ({ stage_id: `s${index}`, kind })),
  };
}

describe("purposeForKind", () => {
  it("maps every stage kind the backend can emit to a workbench purpose", () => {
    expect(purposeForKind("lint")).toBe("lint");
    expect(purposeForKind("simulation")).toBe("simulation");
    expect(purposeForKind("formal")).toBe("formal");
    expect(purposeForKind("coverage")).toBe("coverage");
    expect(purposeForKind("mutation")).toBe("mutation");
    expect(purposeForKind("synthesis")).toBe("synthesis");
    expect(purposeForKind("netlist")).toBe("netlist");
    // 物理实现的多个阶段收敛到同一个 backend 用途，避免抽屉里出现八个同义按钮。
    for (const kind of ["openroad", "demo_backend", "floorplan", "placement", "cts", "routing", "sta", "drc", "lvs", "ppa", "bitstream"]) {
      expect(purposeForKind(kind)).toBe("backend");
    }
  });

  it("refuses to guess a purpose for an unregistered kind", () => {
    expect(purposeForKind("sentient_vibes")).toBeNull();
  });

  it("has a translation key for every purpose it can return", () => {
    // 每个 kind 都必须落到一个有文案的用途；"backend" 是用途不是 kind，不能混进来。
    const kinds = ["lint", "simulation", "formal", "coverage", "mutation", "synthesis", "netlist", "openroad"];
    const purposes = kinds.map((kind) => purposeForKind(kind));
    expect(purposes.every((purpose) => purpose !== null)).toBe(true);
    expect(purposes.map((purpose) => PURPOSE_LABEL_KEYS[purpose as keyof typeof PURPOSE_LABEL_KEYS]))
      .toEqual(["purpose.lint", "purpose.simulation", "purpose.formal", "purpose.coverage",
        "purpose.mutation", "purpose.synthesis", "purpose.netlist", "purpose.backend"]);
  });
});

describe("profilePurposes", () => {
  it("deduplicates while keeping the server order of the DAG", () => {
    const p = profile("advanced", 1, ["lint", "simulation", "formal", "synthesis", "netlist", "openroad"]);
    expect(profilePurposes(p)).toEqual(["lint", "simulation", "formal", "synthesis", "netlist", "backend"]);
  });

  it("skips unknown kinds instead of inventing a chip for them", () => {
    expect(profilePurposes(profile("x", 1, ["simulation", "mystery"]))).toEqual(["simulation"]);
  });

  it("returns nothing for an empty stage list rather than a default", () => {
    expect(profilePurposes(profile("empty", 1, []))).toEqual([]);
  });
});

describe("profileGroup", () => {
  it("files any profile that touches synthesis, netlist or backend under physical implementation", () => {
    expect(profileGroup(profile("eda", 1, ["lint", "simulation"]))).toBe("verify");
    expect(profileGroup(profile("adv", 1, ["lint", "simulation", "synthesis", "netlist"]))).toBe("implement");
    expect(profileGroup(profile("rtl", 1, ["openroad"]))).toBe("implement");
    // 没有可识别用途的 profile 不能凭空出现在实现区，交给 unknownKinds 说明。
    expect(profileGroup(profile("odd", 1, ["mystery"]))).toBe("verify");
  });
});

describe("classifyProfiles", () => {
  it("partitions the catalog and surfaces kinds the frontend does not know", () => {
    const catalog = classifyProfiles([
      profile("SIMULATION_PROFILE", 1, ["simulation"]),
      profile("EDA_PROFILE", 1, ["lint", "simulation"]),
      profile("ADVANCED_RELEASE", 1, ["lint", "simulation", "formal", "synthesis", "netlist"]),
      profile("FUTURE", 1, ["emulation"]),
    ]);
    expect(catalog.verify.map((p) => p.workflow_id)).toEqual(["SIMULATION_PROFILE", "EDA_PROFILE", "FUTURE"]);
    expect(catalog.implement.map((p) => p.workflow_id)).toEqual(["ADVANCED_RELEASE"]);
    expect(catalog.unknownKinds).toEqual(["emulation"]);
  });

  it("lists each unknown kind once", () => {
    const catalog = classifyProfiles([
      profile("a", 1, ["mystery", "simulation"]),
      profile("b", 1, ["mystery", "formal"]),
    ]);
    expect(catalog.unknownKinds).toEqual(["mystery"]);
  });

  it("yields two empty groups when the server has no runnable profile", () => {
    // 镜像未配置时后端返回空目录；这里必须原样为空，前端才显示“没有可提交流程”。
    expect(classifyProfiles([])).toEqual({ verify: [], implement: [], unknownKinds: [] });
  });
});

describe("profileKey", () => {
  it("matches the server workflow_id@version convention", () => {
    expect(profileKey({ workflow_id: "SIMULATION_PROFILE", version: 3 })).toBe("SIMULATION_PROFILE@3");
  });
});

describe("submissionBlocker", () => {
  it("allows submission only when a design and an immutable revision are both selected", () => {
    expect(submissionBlocker({ designId: "d", revisionId: "r", loadingDesigns: false, loadingRevisions: false })).toBe("");
  });

  it("blocks on a missing design before anything else", () => {
    expect(submissionBlocker({ designId: "", revisionId: "r", loadingDesigns: false, loadingRevisions: false }))
      .toBe("workbench.blocker.noDesign");
  });

  it("blocks while revisions are still loading instead of flashing a disabled button", () => {
    expect(submissionBlocker({ designId: "d", revisionId: "", loadingDesigns: false, loadingRevisions: true }))
      .toBe("workbench.blocker.loading");
  });

  it("explains that a run needs a committed revision when none exists", () => {
    expect(submissionBlocker({ designId: "d", revisionId: "", loadingDesigns: false, loadingRevisions: false }))
      .toBe("workbench.blocker.noRevision");
  });
});
