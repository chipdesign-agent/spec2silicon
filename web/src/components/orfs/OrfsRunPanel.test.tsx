/**
 * ORFS 面板：接线正确性 + 三条红线在界面上的体现。
 *
 * 1. 提交体必须带 scope 与该 revision 的真实正文（不是草稿、不是空串）；
 * 2. 未到终态时一个数字都不能出现，报告给了才显示，缺键显示「—」；
 * 3. `signoff: false` 与口径说明常驻，viewer 角色不能发起运行。
 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { createEnterpriseClient, type SpaceRefV3 } from "../../api/enterprise";
import { I18nProvider } from "../../i18n/I18nContext";
import { OrfsRunPanel } from "./OrfsRunPanel";

const scope: SpaceRefV3 = { tenant: "acme", project: "chip", workspace: "main" };
const designId = "d".repeat(32);
const revisionId = "r".repeat(32);
const runId = "1".repeat(32);
const orfsRoot = "/api/v3/implementation/orfs-runs";
const RTL_TEXT = "module fifo (input clk); endmodule\n";

const revisionSummary = {
  schema: 1, design_id: designId, revision_id: revisionId, seq: 3,
  snapshot_hash: `sha256:${"a".repeat(64)}`, parent_revision_id: null, restored_from: null,
  message: "fifo v3", created_by: "user:aw", created_at: "2026-12-08T10:00:00Z",
  top_module: "fifo", entry_file: "rtl/fifo.sv", verification_package: "default",
  file_count: 1, total_bytes: RTL_TEXT.length, manifest_identity_required: false,
};

const revisionView = {
  schema: 1, design_id: designId, revision_id: revisionId, seq: 3, identity_schema: 2,
  snapshot_hash: `sha256:${"a".repeat(64)}`, parent_revision_id: null, message: "fifo v3",
  created_by: "user:aw", created_at: "2026-12-08T10:00:00Z", structure: null,
  source: {
    schema: 4, design_id: designId, base_revision_id: null, top_module: "fifo",
    entry_file: "rtl/fifo.sv", compile_order: ["rtl/fifo.sv"], include_dirs: [],
    parameters: {}, declared_ports: null, constraints: [], generation: [], assets: [],
    legacy_toolchain: null,
    files: [{ path: "rtl/fifo.sv", role: "source", size_bytes: RTL_TEXT.length, file_digest: "sha256:x", artifact: null }],
  },
};

const fileView = {
  schema: 1, design_id: designId, path: "rtl/fifo.sv", role: "source", text: RTL_TEXT,
  checksum: `sha256:${"b".repeat(64)}`, size_bytes: RTL_TEXT.length,
  source_version: 1, source_checksum: null, revision_id: revisionId,
};

const PPA = {
  instance_area_um2: 6795.27, core_area_um2: 14589.0, die_area_um2: 16040.2, utilization: 0.46578,
  instance_count: 1795, stdcell_count: 582, sequential_count: 149,
  setup_ws_ns: 6.10935, setup_tns_ns: 0.0, hold_ws_ns: 0.543765, hold_tns_ns: 0.0,
  fmax_hz: 257027000.0, power_total_w: 0.00134123, power_internal_w: 0.00104928,
  power_switching_w: 0.000291949, power_leakage_w: 0.00000209563,
  setup_violation_count: 0, hold_violation_count: 0, flow_error_count: 0, flow_warning_count: 0,
};

function orfsReport(overrides: Record<string, unknown> = {}) {
  return {
    signoff: false, simulation_pass: false, status: "OK", run_id: "run-20261209",
    platform: "sky130hd", design: "fifo", isolation: "docker", reason: "",
    ppa: { ...PPA }, route_drc_violations: 0, artifacts: { "6_final.gds": {} },
    evidence: {}, timing_scope: "single_corner_orfs_finish", drc_scope: "detailed_router_only",
    ...overrides,
  };
}

function orfsRun(overrides: Record<string, unknown> = {}) {
  return {
    run_id: runId, status: "running", design_id: designId, revision_id: revisionId,
    top_module: "fifo", platform: "sky130hd", requested_by: "user:aw", reason: "",
    created_at: "2026-12-09T06:51:30", started_at: "2026-12-09T06:51:31", finished_at: null,
    report: null, ...overrides,
  };
}

/** 本项目不装 jest-dom：命中就靠 getBy* 抛错，状态看 DOM 属性。 */
function submitButton(): HTMLButtonElement {
  return screen.getByRole("button", { name: "Run ORFS" }) as HTMLButtonElement;
}

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

type Handler = (url: string, init: RequestInit) => Response;

function mount(handler: Handler, canManage = true) {
  const fetchImpl = vi.fn<typeof fetch>(async (input, init = {}) => handler(String(input), init));
  const client = createEnterpriseClient({ fetchImpl });
  render(<I18nProvider initialLang="en">
    <OrfsRunPanel api={client.workspace(scope)} ide={client.ide(scope)} designId={designId} canManage={canManage} />
  </I18nProvider>);
  return fetchImpl;
}

/** 只读设计侧默认路由；ORFS 相关 URL 交给用例自己接管。 */
function designRoutes(orfs: Handler): Handler {
  return (url, init) => {
    if (url.startsWith(orfsRoot)) return orfs(url, init);
    if (url.includes("/revisions?limit=")) return json({ items: [revisionSummary] });
    if (url.includes(`/revisions/${revisionId}`)) return json(revisionView);
    if (url.includes("/files/")) return json(fileView);
    throw new Error(`unexpected url ${url}`);
  };
}

beforeEach(() => { vi.restoreAllMocks(); });

describe("OrfsRunPanel", () => {
  it("shows no PPA number while the run is still in flight", async () => {
    mount(designRoutes((url) => {
      if (url.includes(`/${runId}?`)) return json(orfsRun());
      return json({ runs: [orfsRun()], total: 1 });
    }));

    await waitFor(() => expect(screen.getByText("fifo")).toBeTruthy());
    expect(screen.getByText(/Waiting for the tool report/)).toBeTruthy();
    expect(screen.queryByText("6795.27")).toBeNull();
    expect(screen.queryByText("582")).toBeNull();
  });

  it("renders the tool report once the run reaches a terminal state", async () => {
    mount(designRoutes((url, init) => {
      if (url.includes(`/${runId}?`) && init.method !== "POST") {
        return json(orfsRun({ status: "succeeded", report: orfsReport() }));
      }
      return json({ runs: [orfsRun()], total: 1 });
    }));

    await waitFor(() => expect(screen.getByText("6795.27 um²")).toBeTruthy());
    expect(screen.getByText("582")).toBeTruthy();
    expect(screen.getByText("257.027 MHz")).toBeTruthy();
    // 口径行是「标签: 值」两段文本节点，只能部分匹配。
    expect(screen.getByText(/single_corner_orfs_finish/)).toBeTruthy();
    expect(screen.getByText(/detailed_router_only/)).toBeTruthy();
    expect(screen.getByText("signoff: false")).toBeTruthy();
  });

  it("surfaces the failure reason instead of an empty metric table", async () => {
    mount(designRoutes((url) => {
      if (url.includes(`/${runId}?`)) {
        return json(orfsRun({ status: "failed", reason: "openroad 未在容器内找到", report: null }));
      }
      return json({ runs: [orfsRun()], total: 1 });
    }));

    await waitFor(() => expect(screen.getByText("openroad 未在容器内找到")).toBeTruthy());
    expect(screen.getByText(/produced no report/)).toBeTruthy();
    expect(screen.queryByText("6795.27 um²")).toBeNull();
  });

  it("submits the revision's file text together with the bound scope", async () => {
    const fetchImpl = mount(designRoutes((url, init) => {
      if (url.startsWith(orfsRoot) && init.method === "POST") {
        return json(orfsRun({ status: "pending", report: null }), 202);
      }
      if (url.includes(`/${runId}?`)) return json(orfsRun({ status: "pending" }));
      return json({ runs: [], total: 0 });
    }));

    await waitFor(() => expect(submitButton().disabled).toBe(false));
    fireEvent.click(submitButton());

    await waitFor(() => {
      const post = fetchImpl.mock.calls.find(([, init]) => init?.method === "POST");
      expect(post).toBeDefined();
    });
    const [url, init] = fetchImpl.mock.calls.find(([, call]) => call?.method === "POST")!;
    expect(String(url)).toBe(orfsRoot);
    const body = JSON.parse(String(init!.body)) as Record<string, unknown>;
    expect(body).toMatchObject({
      tenant: scope.tenant, project: scope.project, workspace: scope.workspace,
      design_id: designId, revision_id: revisionId, top: "fifo", rtl_source: RTL_TEXT,
      platform: "sky130hd", clock_port: "clk", clock_period_ns: 10, core_utilization: 40,
    });
  });

  it("does not submit when the selected file has no text", async () => {
    const fetchImpl = mount((url) => {
      if (url.startsWith(orfsRoot)) return json({ runs: [], total: 0 });
      if (url.includes("/revisions?limit=")) return json({ items: [revisionSummary] });
      if (url.includes(`/revisions/${revisionId}`)) return json(revisionView);
      if (url.includes("/files/")) return json({ ...fileView, text: "   \n" });
      throw new Error(`unexpected url ${url}`);
    });

    await waitFor(() => expect(submitButton().disabled).toBe(false));
    fireEvent.click(submitButton());

    await waitFor(() => expect(screen.getByRole("alert")).toBeTruthy());
    expect(screen.getByText(/no content/)).toBeTruthy();
    // 空正文必须在客户端就拦下：不能占后端在飞名额，也不能落一行 pending。
    expect(fetchImpl.mock.calls.filter(([, call]) => call?.method === "POST")).toHaveLength(0);
  });

  it("keeps a viewer from starting a run", async () => {
    mount(designRoutes(() => json({ runs: [], total: 0 })), false);
    await waitFor(() => expect(submitButton().disabled).toBe(true));
    expect(screen.getByText(/cannot start backend runs/)).toBeTruthy();
  });
});
