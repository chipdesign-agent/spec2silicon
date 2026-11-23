/** 阶段归并：同一阶段取最大 attempt 作为最终结论。 */
import { describe, expect, it } from "vitest";

import type { StageResult } from "../api/types";
import { findStage, groupStages, statusTone } from "./stages";

function stageResult(overrides: Partial<StageResult> & Pick<StageResult, "stage" | "attempt">): StageResult {
  return {
    status: "FAILED",
    rtl_checksum: null,
    reason_code: null,
    artifacts: [],
    simulation: null,
    formal_tasks: [],
    eda: null,
    ...overrides,
  };
}

describe("groupStages", () => {
  it("keeps the highest attempt as the final result", () => {
    const groups = groupStages([
      stageResult({ stage: "visible", attempt: 0, status: "FAILED" }),
      stageResult({ stage: "visible", attempt: 2, status: "PASSED" }),
      stageResult({ stage: "visible", attempt: 1, status: "FAILED" }),
    ]);

    expect(groups).toHaveLength(1);
    expect(groups[0]?.final.attempt).toBe(2);
    expect(groups[0]?.final.status).toBe("PASSED");
    expect(groups[0]?.previous.map((item) => item.attempt)).toEqual([0, 1]);
  });

  it("orders stages by the pipeline order, not by input order", () => {
    const groups = groupStages([
      stageResult({ stage: "hidden", attempt: 0 }),
      stageResult({ stage: "spec", attempt: 0 }),
      stageResult({ stage: "lint", attempt: 0 }),
    ]);

    expect(groups.map((group) => group.stage)).toEqual(["spec", "lint", "hidden"]);
  });

  it("finds a stage group by name", () => {
    const groups = groupStages([stageResult({ stage: "synth", attempt: 0, status: "PASSED" })]);
    expect(findStage(groups, "synth")?.final.status).toBe("PASSED");
    expect(findStage(groups, "backend")).toBeUndefined();
  });
});

describe("statusTone", () => {
  it("keeps unavailable tool states distinct from plain failures", () => {
    expect(statusTone("PASSED")).toBe("ok");
    expect(statusTone("FAILED")).toBe("bad");
    expect(statusTone("TIMEOUT")).toBe("warn");
    expect(statusTone("NOT_INSTALLED")).toBe("muted");
    expect(statusTone("LICENSE_UNAVAILABLE")).toBe("muted");
    expect(statusTone("UNSUPPORTED")).toBe("muted");
  });
});
