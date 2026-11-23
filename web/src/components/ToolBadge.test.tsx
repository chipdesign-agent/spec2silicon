/** 工具徽章契约：绑定/回退/失效的展示不得暗示 PASS。 */
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import type { RouteDecisionViewV3, ToolBindingViewV3 } from "../api/enterprise";
import { ToolBadge, toolBadgeFromBinding, toolBadgeFromSelection } from "./ToolBadge";

afterEach(cleanup);

const binding: ToolBindingViewV3 = {
  binding_id: "0123456789abcdef0123456789abcdef",
  tenant: "acme",
  project: "p1",
  workspace: "w1",
  owner: "user:alice",
  run_id: "fedcba9876543210fedcba9876543210",
  stage: "sim",
  requested_entry_id: null,
  requested_revision: null,
  entry_id: "cocotb.sim",
  revision: 3,
  fallback: false,
  fallback_reason: "",
  params: { test_module: "fifo_test" },
  evidence_checksum: null,
  created_by: "user:alice",
  created_at: "2026-01-01T00:00:00Z",
  invalidated_at: null,
  invalid_reason: "",
  active: true,
};

const decision: RouteDecisionViewV3 = {
  stage: "sim",
  requested_entry_id: null,
  selected: {
    entry_id: "cocotb.sim",
    revision: 3,
    health: "healthy",
    // 签核级工具才应带出 signoff 徽章；本例断言该徽章必须出现。
    signoff: true,
    native_report: "results.xml",
    equivalence_class: "sim-results-xml",
    entry_kind: "tool",
    source_kind: "open_source",
    ecosystem: "cocotb",
    adapter: "cocotb",
    parser: "results-xml",
    formal_task_id: null,
    formal_mode: null,
  },
  fallback: false,
  fallback_reason: "",
  strict: false,
  params: { test_module: "fifo_test" },
  rejections: [],
  formal_task_id: null,
  formal_mode: null,
  blocked: false,
  decided_at: "2026-01-01T00:00:00Z",
};

describe("ToolBadge", () => {
  it("只显示登记工具，不把绑定渲染成 PASS", () => {
    render(<ToolBadge tool={toolBadgeFromBinding(binding)} />);
    expect(screen.getByText("cocotb.sim@r3")).toBeTruthy();
    expect(screen.queryByText(/PASS/)).toBeNull();
  });

  it("回退显式标注原始工具", () => {
    render(
      <ToolBadge
        tool={toolBadgeFromBinding({
          ...binding,
          fallback: true,
          requested_entry_id: "verilator.sim",
          fallback_reason: "verilator.sim 不可用（health）",
        })}
      />,
    );
    expect(screen.getByText("fallback")).toBeTruthy();
  });

  it("失效绑定保留展示但标成 invalidated", () => {
    render(
      <ToolBadge
        tool={toolBadgeFromBinding({
          ...binding,
          invalidated_at: "2026-01-02T00:00:00Z",
          invalid_reason: "tool_revision_changed",
          active: false,
        })}
      />,
    );
    expect(screen.getByText("invalidated")).toBeTruthy();
  });

  it("路由选中项带出健康与 signoff，缺选中时不给徽章", () => {
    const info = toolBadgeFromSelection(decision);
    if (info === null) {
      throw new Error("选中工具必须能生成徽章");
    }
    render(<ToolBadge tool={info} />);
    expect(screen.getByText("health healthy")).toBeTruthy();
    expect(screen.getByText("signoff")).toBeTruthy();
    expect(
      toolBadgeFromSelection({ ...decision, selected: null, blocked: true, rejections: [] }),
    ).toBeNull();
  });
});
