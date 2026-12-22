/**
 * ORFS 契约层：重点是「缺键不能说成 0」与「非有限数必须炸」。
 *
 * 后端 report 是 dict 透传（无 response_model 兜底），一旦上游改了键名或塞进
 * 字符串数字，界面不能安静地把它们显示成 0 —— 那等于伪造 PPA（红线 8）。
 */
import { describe, expect, it } from "vitest";

import {
  ORFS_MISSING,
  isOrfsActive,
  orfsArtifactRole,
  orfsArtifactRows,
  orfsHasLayoutBody,
  orfsMetricRows,
  orfsNumber,
  orfsScaled,
  parseOrfsArtifacts,
  parseOrfsReport,
  parseOrfsRun,
  parseOrfsRunList,
} from "./orfs";

// 数值取自真实 E2E 的 6_report.json（见 PROGRESS.md Phase 12），不是编的样例。
const REAL_PPA = {
  instance_area_um2: 6795.27, core_area_um2: 14589.0, die_area_um2: 16040.2, utilization: 0.46578,
  instance_count: 1795, stdcell_count: 582, sequential_count: 149,
  setup_ws_ns: 6.10935, setup_tns_ns: 0.0, hold_ws_ns: 0.543765, hold_tns_ns: 0.0,
  fmax_hz: 257027000.0,
  power_total_w: 0.00134123, power_internal_w: 0.00104928,
  power_switching_w: 0.000291949, power_leakage_w: 0.00000209563,
  setup_violation_count: 0, hold_violation_count: 0, flow_error_count: 0, flow_warning_count: 0,
};

function report(overrides: Record<string, unknown> = {}) {
  return {
    signoff: false, simulation_pass: false, status: "OK", run_id: "run-1",
    platform: "sky130hd", design: "fifo", isolation: "docker", reason: "",
    ppa: { ...REAL_PPA }, route_drc_violations: 0,
    timing_scope: "single_corner_orfs_finish", drc_scope: "detailed_router_only",
    artifacts: { "6_final.gds": { checksum: "sha256:" + "a".repeat(64) } },
    ...overrides,
  };
}

function run(overrides: Record<string, unknown> = {}) {
  return {
    run_id: "1".repeat(32), status: "succeeded", design_id: "2".repeat(32),
    revision_id: "3".repeat(32), top_module: "fifo", platform: "sky130hd",
    requested_by: "user:aw", reason: "", created_at: "2026-12-09T06:51:30",
    started_at: null, finished_at: null, report: report(), ...overrides,
  };
}

function row(label: string): string {
  const found = orfsMetricRows(parseOrfsReport(report())).find((item) => item.label === label);
  if (!found) throw new Error(`missing metric row: ${label}`);
  return found.value;
}

describe("parseOrfsRun", () => {
  it("reads the documented fields verbatim", () => {
    const view = parseOrfsRun(run());
    expect(view.runId).toBe("1".repeat(32));
    expect(view.status).toBe("succeeded");
    expect(view.report?.artifactCount).toBe(1);
    expect(view.report?.timingScope).toBe("single_corner_orfs_finish");
    expect(view.report?.signoff).toBe(false);
  });

  it("keeps null timestamps null instead of inventing a moment", () => {
    const view = parseOrfsRun(run({ created_at: null }));
    expect(view.createdAt).toBeNull();
  });

  it("rejects an unknown status rather than rendering it as pending", () => {
    expect(() => parseOrfsRun(run({ status: "cancelled" }))).toThrow(/unknown status/);
  });

  it("rejects a non-string id instead of showing undefined", () => {
    expect(() => parseOrfsRun(run({ run_id: 12 }))).toThrow(/run_id is not a string/);
  });
});

describe("parseOrfsRunList", () => {
  it("requires the runs envelope", () => {
    expect(() => parseOrfsRunList({ total: 0 })).toThrow(/missing runs/);
    expect(parseOrfsRunList({ runs: [], total: 0 })).toEqual([]);
  });

  it("propagates a single malformed row rather than silently dropping evidence", () => {
    expect(() => parseOrfsRunList({ runs: [run(), { run_id: "x" }] })).toThrow();
  });
});

describe("parseOrfsReport", () => {
  it("returns null when the tool produced no report at all", () => {
    expect(parseOrfsReport(null)).toBeNull();
    expect(orfsMetricRows(null)).toEqual([]);
  });

  it("refuses a string number, which is a schema mismatch not a zero", () => {
    expect(() => parseOrfsReport(report({ ppa: { ...REAL_PPA, stdcell_count: "582" } })))
      .toThrow(/stdcell_count is not finite/);
  });

  it("refuses NaN / Infinity that would silently render as garbage", () => {
    expect(() => parseOrfsReport(report({ ppa: { ...REAL_PPA, fmax_hz: Number.NaN } })))
      .toThrow(/fmax_hz is not finite/);
  });

  it("treats a missing ppa object as no numbers, never as zeros", () => {
    const view = parseOrfsReport(report({ ppa: null, route_drc_violations: null }));
    expect(view?.ppa).toBeNull();
    const rows = orfsMetricRows(view);
    expect(rows.length).toBeGreaterThan(0);
    expect(rows.every((item) => item.value.includes(ORFS_MISSING))).toBe(true);
  });

  it("separates a tool-reported zero from an absent number", () => {
    // 同样两行：报告给了 0 显示 "0"，缺键显示 "—"，界面不能把两者混为一谈。
    const clean = orfsMetricRows(parseOrfsReport(report()));
    expect(clean.find((item) => item.label === "Route DRC violations")?.value).toBe("0");
    const absent = orfsMetricRows(parseOrfsReport(report({ route_drc_violations: null })));
    expect(absent.find((item) => item.label === "Route DRC violations")?.value).toBe(ORFS_MISSING);
  });
});

describe("number formatting", () => {
  it("formats report values without rounding away real precision", () => {
    expect(row("Instance area")).toBe("6795.27 um²");
    expect(row("Std cells")).toBe("582");
    expect(row("fmax")).toBe("257.027 MHz");
    expect(row("Total power")).toBe("1.3412 mW");
    expect(row("Utilization")).toBe("46.58");
    expect(row("Setup TNS")).toBe("0 ns");
  });

  it("trims padding zeros but never digits of an integer", () => {
    expect(orfsNumber(100, 2)).toBe("100");
    expect(orfsNumber(1.5, 3)).toBe("1.5");
    expect(orfsScaled(0.46578, 100, 2)).toBe("46.58");
  });

  it("renders null as the em dash placeholder", () => {
    expect(orfsNumber(null)).toBe(ORFS_MISSING);
    expect(orfsScaled(null, 1e3)).toBe(ORFS_MISSING);
  });
});

describe("lifecycle", () => {
  it("polls only while pending or running", () => {
    expect(isOrfsActive("pending")).toBe(true);
    expect(isOrfsActive("running")).toBe(true);
    expect(isOrfsActive("succeeded")).toBe(false);
    expect(isOrfsActive("failed")).toBe(false);
  });
});

describe("parseOrfsArtifacts", () => {
  // 后端 value 是完整 ArtifactRef；老归档/精简报告可能只带 checksum。
  const full = {
    run_id: "run-1", name: "6_final_gds", version: 3, filename: "6_final.gds",
    checksum: "sha256:" + "b".repeat(64), size_bytes: 204857,
    media_type: "application/octet-stream", kind: "backend",
  };

  it("keeps the archive keys the report actually carries", () => {
    const rows = parseOrfsArtifacts({ "6_final.gds": full, "6_report.json": { checksum: "sha256:c" } });
    expect(rows.map((item) => item.name)).toEqual(["6_final.gds", "6_report.json"]);
    expect(rows[0]).toEqual({
      name: "6_final.gds", checksum: full.checksum, filename: "6_final.gds",
      version: 3, size_bytes: 204857, media_type: "application/octet-stream", kind: "backend",
    });
  });

  it("leaves absent reference fields null instead of defaulting them", () => {
    const rows = parseOrfsArtifacts({ "6_final.gds": { checksum: "sha256:a" } });
    expect(rows[0]).toEqual({
      name: "6_final.gds", checksum: "sha256:a", filename: null, version: null,
      size_bytes: null, media_type: null, kind: null,
    });
  });

  it("treats a missing artifacts block as an empty inventory", () => {
    expect(parseOrfsArtifacts(undefined)).toEqual([]);
    expect(parseOrfsArtifacts(null)).toEqual([]);
    expect(parseOrfsReport(report({ artifacts: undefined }))?.artifacts).toEqual([]);
    expect(parseOrfsReport(report({ artifacts: undefined }))?.artifactCount).toBe(0);
  });

  it("refuses a non-object entry because the archive shape is no longer known", () => {
    expect(() => parseOrfsArtifacts({ "6_final.gds": "204857" })).toThrow(/artifact 6_final.gds is not an object/);
  });

  it("refuses a version that is not a finite number rather than rendering vNaN", () => {
    expect(() => parseOrfsArtifacts({ "6_final.gds": { ...full, version: "3" } })).toThrow(/version is not finite/);
  });
});

describe("physical view helpers", () => {
  const rows = (names: string[]) => orfsArtifactRows(names.map((name) => ({
    name, checksum: null, filename: null, version: null, size_bytes: null, media_type: null, kind: null,
  })));

  it("maps layout bodies, netlist and parasitics by their real suffixes", () => {
    expect(orfsArtifactRole("6_final.gds")).toBe("layout");
    expect(orfsArtifactRole("6_final.def")).toBe("layout");
    expect(orfsArtifactRole("6_final.odb")).toBe("layout");
    expect(orfsArtifactRole("6_final.v")).toBe("netlist");
    expect(orfsArtifactRole("6_final.spef")).toBe("timing");
    expect(orfsArtifactRole("5_route_drc.rpt")).toBe("report");
  });

  it("does not misread a .sv source as a netlist", () => {
    // `foo.sv` 同样以 `.v` 结尾：顺序写反了就会把输入源码归成网表。
    expect(orfsArtifactRole("async_fifo.sv")).toBe("input");
    expect(orfsArtifactRole("6_final.v")).toBe("netlist");
  });

  it("orders layout bodies first so the renderable files are visible without scrolling", () => {
    const ordered = rows(["6_report.json", "6_final.odb", "fifo.sv", "6_final.v"]).map((row) => row.name);
    expect(ordered).toEqual(["6_final.odb", "6_final.v", "6_report.json", "fifo.sv"]);
  });

  it("reports whether any layout body exists", () => {
    expect(orfsHasLayoutBody(rows(["6_report.json"]))).toBe(false);
    expect(orfsHasLayoutBody(rows(["6_final.gds"]))).toBe(true);
    expect(orfsHasLayoutBody([])).toBe(false);
  });
});
