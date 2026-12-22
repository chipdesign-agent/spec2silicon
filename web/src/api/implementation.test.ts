/**
 * 实现流 / 执行环境契约层的解析规则。
 *
 * 后端 `environments` 返回裸 dict（没有 response_model），`flows` 有 DTO。
 * 这一层的价值就在于：字段不齐或类型不对时**抛错**，让页面显示"读不到"，
 * 而不是把缺字段渲染成空字符串或 0 —— 那会被读成"后端说没有"。
 */
import { describe, expect, it } from "vitest";

import {
  domainsPresent,
  parseImplementationEnvironments,
  parseImplementationFlows,
} from "./implementation";

const flowPayload = {
  flow_id: "asic-orfs",
  display_name: "ASIC ORFS",
  domain: "asic",
  version: 2,
  description: "synth → pnr",
  stage_order: ["synth"],
  edges: [],
  stages: [{
    stage_id: "synth",
    kind: "synthesis",
    tool_category: "synthesis",
    tool_target: "asic",
    description: "Yosys",
    input_names: ["rtl"],
    output_names: ["netlist"],
  }],
};

describe("parseImplementationFlows", () => {
  it("keeps every field the backend declared and ignores extra ones", () => {
    const view = parseImplementationFlows({ flows: [flowPayload], total: 1 });
    expect(view.flows).toHaveLength(1);
    expect(view.flows[0]).toEqual({
      flow_id: "asic-orfs",
      display_name: "ASIC ORFS",
      domain: "asic",
      version: 2,
      description: "synth → pnr",
      stages: [{
        stage_id: "synth", kind: "synthesis", tool_category: "synthesis",
        tool_target: "asic", description: "Yosys",
      }],
    });
    // 没有 source 字段时如实标注来源未知，不冒认成注册表事实。
    expect(view.source).toBe("builtin_registry");
    expect(view.total).toBe(1);
  });

  it("treats an empty catalog as empty rather than an error", () => {
    expect(parseImplementationFlows({ flows: [], total: 0 }).flows).toEqual([]);
  });

  it("refuses a payload without a flows array", () => {
    expect(() => parseImplementationFlows({ total: 0 })).toThrow(/missing flows/);
    expect(() => parseImplementationFlows(null)).toThrow(/missing flows/);
    expect(() => parseImplementationFlows({ flows: "nope", total: 1 })).toThrow(/missing flows/);
  });

  it("refuses a flow whose stage list is absent or whose version is not a number", () => {
    expect(() => parseImplementationFlows({ flows: [{ ...flowPayload, stages: undefined }], total: 1 }))
      .toThrow(/flow is missing stages/);
    expect(() => parseImplementationFlows({ flows: [{ ...flowPayload, version: "2" }], total: 1 }))
      .toThrow(/version is not a finite number/);
  });

  it("keeps unknown domains verbatim instead of folding them into fpga/asic", () => {
    const view = parseImplementationFlows({
      flows: [{ ...flowPayload, domain: "analog" }], total: 1,
    });
    expect(view.flows[0]?.domain).toBe("analog");
  });
});

describe("parseImplementationEnvironments", () => {
  const env = {
    environment_id: "cda-eda-simulation",
    name: "CDA EDA",
    description: "Verilator + cocotb",
    runtime_type: "docker",
    toolchain: { tools: [{ name: "verilator", version: "5.050" }] },
    capability_bindings: ["verilator"],
    status: "active",
  };

  it("flattens the toolchain and keeps the declared source", () => {
    const view = parseImplementationEnvironments({ environments: [env], total: 1, source: "mysql" });
    expect(view.source).toBe("mysql");
    expect(view.environments[0]).toEqual({
      environment_id: "cda-eda-simulation",
      name: "CDA EDA",
      description: "Verilator + cocotb",
      runtime_type: "docker",
      tools: [{ name: "verilator", version: "5.050" }],
      capability_bindings: ["verilator"],
      status: "active",
    });
  });

  it("reports no tools instead of inventing them when toolchain is missing", () => {
    const view = parseImplementationEnvironments({ environments: [{ ...env, toolchain: undefined }], total: 1 });
    expect(view.environments[0]?.tools).toEqual([]);
  });

  it("falls back to the row count when total is absent, and to unknown source", () => {
    const view = parseImplementationEnvironments({ environments: [env] });
    expect(view.total).toBe(1);
    expect(view.source).toBe("unknown");
  });

  it("refuses a payload without an environments array", () => {
    expect(() => parseImplementationEnvironments({ total: 0 })).toThrow(/missing environments/);
  });

  it("refuses an environment without an identifier", () => {
    expect(() => parseImplementationEnvironments({ environments: [{ name: "x" }] }))
      .toThrow(/environment_id is not a string/);
  });
});

describe("domainsPresent", () => {
  it("lists only domains that actually occur, sorted and deduplicated", () => {
    const flows = [
      { domain: "asic" }, { domain: "fpga" }, { domain: "asic" }, { domain: "analog" },
    ] as never[];
    expect(domainsPresent(flows)).toEqual(["analog", "asic", "fpga"]);
  });

  it("returns nothing for an empty catalog so the UI shows just the All filter", () => {
    expect(domainsPresent([])).toEqual([]);
  });
});
