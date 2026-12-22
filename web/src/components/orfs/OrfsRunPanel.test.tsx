/**
 * ORFS 面板：接线正确性 + 三条红线在界面上的体现。
 *
 * 1. 提交体必须带 scope 与该 revision 的真实正文（不是草稿、不是空串）；
 * 2. 未到终态时一个数字都不能出现，报告给了才显示，缺键显示「—」；
 * 3. `signoff: false` 与口径说明常驻，viewer 角色不能发起运行；
 * 4. 物理视图占整行，不嵌在两栏网格内（否则画布会被层面板挤没）。
 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router-dom";
import { ProductSessionContext } from "../ProductSessionContext";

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

function mount(handler: Handler, canManage = true, workspace?: React.ComponentProps<typeof OrfsRunPanel>["workspace"]) {
  const fetchImpl = vi.fn<typeof fetch>(async (input, init = {}) => handler(String(input), init));
  const client = createEnterpriseClient({ fetchImpl });
  render(<I18nProvider initialLang="en"><MemoryRouter><ProductSessionContext.Provider value={{ client, scope,
    session: { data: null, loading: false, error: null, spaces: [], needsLogin: false, login: vi.fn(), signOut: vi.fn(), refresh: vi.fn() } }}>
    <OrfsRunPanel api={client.workspace(scope)} ide={client.ide(scope)} designId={designId}
      canManage={canManage} workspace={workspace} />
  </ProductSessionContext.Provider></MemoryRouter></I18nProvider>);
  return fetchImpl;
}

/** 只读设计侧默认路由；ORFS 相关 URL 交给用例自己接管。 */
function designRoutes(orfs: Handler): Handler {
  return (url, init) => {
    if (url.endsWith('/physical-optimizations')) return json({ items: [] });
    if (url.includes('/runs?')) return json({ items: [] });
    if (url.startsWith(orfsRoot)) return orfs(url, init);
    if (url.includes("/revisions?limit=")) return json({ items: [revisionSummary] });
    if (url.includes(`/revisions/${revisionId}`)) return json(revisionView);
    if (url.includes("/files/")) return json(fileView);
    throw new Error(`unexpected url ${url}`);
  };
}

beforeEach(() => { vi.restoreAllMocks(); });

describe("OrfsRunPanel", () => {
  it("opens a strategy experiment from the physical rail, submits inputs and recovers the conclusion on reopen", async () => {
    const id = "e".repeat(32);
    const verificationId = "f".repeat(32);
    const firstTrial = "2".repeat(32);
    const summary = { experiment_id: id, revision_id: revisionId, created_at: "2026-12-16T10:00:00Z", state: "terminal" };
    const control = { policy_id: "a".repeat(64), generator: "fixed-neighbors", objective: "balanced" };
    const challenger = { policy_id: "b".repeat(64), generator: "history-llm", objective: "area" };
    const trials = Array.from({ length: 6 }, (_, idx) => ({
      run_id: String(idx + 2).repeat(32), pair: Math.floor(idx / 2) + 1,
      arm: idx % 2 ? "challenger" : "control", core_utilization: 32 + idx, status: "succeeded",
    }));
    const detail = {
      plan: { ...summary, baseline_run_id: runId, verification_run_id: verificationId,
        control_policy: control, challenger_policy: challenger },
      trials, default_policy: challenger,
      decision: {
        outcome: "promoted", reason: "passes_policy", median_area_improvement: 0.035,
        evidence: [{ run_id: firstTrial, ppa: PPA, route_drc_violations: 0, elapsed_seconds: 25 }],
      },
    };
    let posted: unknown;
    const fallback = designRoutes((url) => url.startsWith(`${orfsRoot}/`)
      ? json(orfsRun({ run_id: firstTrial, status: "succeeded" }))
      : json({ runs: [orfsRun({ status: "succeeded", report: orfsReport({ artifacts: {} }) })], total: 1 }));
    mount((url, init) => {
      if (url.endsWith(`/physical-experiments/${id}`)) return json(detail);
      if (url.endsWith("/physical-experiments")) {
        if (init.method === "POST") {
          posted = JSON.parse(String(init.body));
          return json({ ...detail, trials: trials.map((trial) => ({ ...trial, status: null })),
            decision: null, default_policy: control }, 202);
        }
        return json({ items: posted ? [summary] : [] });
      }
      if (url.includes("/runs?states=PASSED")) return json({
        items: [{ run_id: verificationId, design_revision_id: revisionId, state: "PASSED", manifest: {}, created_at: summary.created_at }],
      });
      return fallback(url, init);
    }, true, { flows: () => null });

    const rail = screen.getByRole("button", { name: "Strategy experiments" });
    fireEvent.click(rail);
    fireEvent.click(screen.getByRole("button", { name: "Classic experiments" }));
    fireEvent.click(await screen.findByRole("button", { name: "New experiment" }));
    const baseline = await screen.findByLabelText("ORFS baseline");
    await screen.findByRole("option", { name: /fifo · sky130hd/ });
    fireEvent.change(baseline, { target: { value: runId } });
    fireEvent.change(screen.getByLabelText("Verification Run · same revision"), { target: { value: verificationId } });
    fireEvent.change(screen.getByLabelText("Challenger objective"), { target: { value: "area" } });
    fireEvent.click(screen.getByRole("button", { name: "Start paired experiment" }));
    expect(await screen.findByText("Challenger promoted")).toBeTruthy();
    expect(posted).toEqual({ baseline_run_id: runId, verification_run_id: verificationId, objective: "area", history_run_ids: [] });
    expect(screen.getByText(/Median area gain 3\.5%/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(screen.queryByText("Challenger promoted")).toBeNull();
    fireEvent.click(rail);
    fireEvent.click(screen.getByRole("button", { name: "Classic experiments" }));
    expect(await screen.findByText("Challenger promoted")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "22222222" }));
    await waitFor(() => expect(rail.getAttribute("aria-expanded")).toBe("false"));
    expect(screen.getByText(/fifo · sky130hd · succeeded · 22222222/)).toBeTruthy();
  });

  it("reports when strategy experiments are unavailable without replacing the canvas", async () => {
    const fallback = designRoutes(() => json({ runs: [], total: 0 }));
    mount((url, init) => url.endsWith("/physical-experiments") ? json({}, 404) : fallback(url, init),
      true, { flows: () => null });
    const viewport = screen.getByRole("region", { name: "Physical Design" }).querySelector(".physical-viewport");
    fireEvent.click(screen.getByRole("button", { name: "Strategy experiments" }));
    fireEvent.click(screen.getByRole("button", { name: "Classic experiments" }));
    expect(await screen.findByText("Strategy experiments are unavailable on this server.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "New experiment" })).toBeNull();
    expect(viewport?.isConnected).toBe(true);
  });

  it("expands the physical workspace and restores it with Escape", async () => {
    mount(designRoutes(() => json({ runs: [], total: 0 })), true, {
      title: "FIFO", flows: () => null,
    });
    const workbench = screen.getByRole("region", { name: "Physical Design" });
    const viewport = workbench.querySelector(".physical-viewport");
    fireEvent.click(screen.getByRole("button", { name: "Enter physical fullscreen" }));
    expect(await screen.findByRole("heading", { name: "FIFO" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Exit physical fullscreen" })).toBeTruthy();
    expect(workbench.querySelector(".physical-viewport")).toBe(viewport);
    fireEvent.click(screen.getByRole("button", { name: "AI Design Copilot" }));
    const assistant = screen.getByRole("complementary", { name: "AI Design Copilot" });
    expect(assistant.closest(".physical-workbench-body")).toBeTruthy();
    fireEvent.keyDown(assistant, { key: "Escape" });
    expect(screen.queryByRole("complementary", {name:"AI Design Copilot"})).toBeNull();
    expect(screen.getByRole("button", { name: "Exit physical fullscreen" })).toBeTruthy();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(await screen.findByRole("button", { name: "Enter physical fullscreen" })).toBeTruthy();
    expect(workbench.querySelector(".physical-viewport")).toBe(viewport);
  });

  it("keeps the viewport mounted while opening and closing edge panels", async () => {
    mount(designRoutes(() => json({ runs: [], total: 0 })), true, {
      title: "FIFO",
      flows: (onSetup) => <button type="button" onClick={onSetup}>Configure ORFS</button>,
    });
    const workbench = screen.getByRole("region", { name: "Physical Design" });
    const viewport = workbench.querySelector(".physical-viewport");
    expect(viewport).not.toBeNull();
    expect(screen.queryByRole("button", { name: "Run ORFS" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Flows" }));
    fireEvent.click(screen.getByRole("button", { name: "Configure ORFS" }));
    expect(await screen.findByRole("button", { name: "Run ORFS" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Configure ORFS" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "PPA / Checks" }));
    expect(screen.queryByRole("button", { name: "Run ORFS" })).toBeNull();
    expect(workbench.querySelector(".physical-viewport")).toBe(viewport);
  });

  it("uses the project flow, submits temporary overrides and shows them in history", async () => {
    const configuration = {
      flow_id: "asic-orfs", flow_version: 1, rtl_path: "rtl/fifo.sv",
      clock_port: "clk", clock_period_ns: 27, core_utilization: 38,
    };
    const fetchImpl = mount(designRoutes((url, init) => {
      if (init.method === "POST") return json(orfsRun({ configuration }), 202);
      if (url.includes(`/${runId}?`)) return json(orfsRun({ configuration }));
      return json({ runs: [], total: 0 });
    }), true, {
      flows: () => null,
      runSetup: {
        data: { flow_id: "asic-orfs", version: 1, source: "project", form: "orfs", available: true },
        error: null, loading: false, refresh: vi.fn(),
      },
    });
    fireEvent.click(screen.getByRole("button", { name: "Run Setup" }));
    const setupDrawer = document.querySelector(".physical-workbench-drawer.is-setup");
    expect(setupDrawer?.classList.contains("is-left")).toBe(true);
    expect(setupDrawer?.classList.contains("is-top")).toBe(false);
    expect(screen.getByText(/Project default · v1/)).toBeTruthy();
    await waitFor(() => expect(submitButton().disabled).toBe(false));
    fireEvent.change(screen.getByLabelText("Clock period (ns)"), { target: { value: "27" } });
    fireEvent.change(screen.getByLabelText("Core utilization (%)"), { target: { value: "38" } });
    fireEvent.click(submitButton());
    expect(await screen.findByText("ORFS · v1")).toBeTruthy();
    expect(screen.getByText("27", { selector: "dd" })).toBeTruthy();
    expect(screen.getByText("38", { selector: "dd" })).toBeTruthy();
    const request = fetchImpl.mock.calls.find(([url, init]) => url === orfsRoot && init?.method === "POST");
    expect(JSON.parse(String(request?.[1]?.body))).toMatchObject({
      flow_version: 1, clock_period_ns: 27, core_utilization: 38,
    });
  });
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

  it("lists the archived artifacts in the physical view and does not draw a placeholder layout", async () => {
    mount(designRoutes((url, init) => {
      if (url.includes(`/${runId}?`) && init.method !== "POST") {
        return json(orfsRun({ status: "succeeded", report: orfsReport({ artifacts: {
          "6_final.gds": {
            checksum: `sha256:${"c".repeat(64)}`, version: 1, size_bytes: 204857,
            media_type: "application/octet-stream", filename: "6_final.gds",
          },
          // 老归档只落了 checksum：正文视图必须显示「未知」，不能显示 0 或空。
          "6_report.json": { checksum: `sha256:${"d".repeat(64)}` },
        } }) }));
      }
      return json({ runs: [orfsRun()], total: 1 });
    }));

    await waitFor(() => expect(screen.getByText("6_final.gds")).toBeTruthy());
    expect(screen.getByText("6_report.json")).toBeTruthy();
    expect(screen.getByText("2 archived entries · 1 of them are layout bodies (GDS / DEF / ODB).")).toBeTruthy();
    expect(screen.getByText("200.1 KiB")).toBeTruthy();
    // 面板真的把物理视图接上了：正文端点已存在，但拿不到 WebGL 上下文时
    // 只能老实说「不可用」，不得画占位版图冒充渲染结果。
    expect(document.querySelector("canvas")).toBeNull();
    expect(screen.getByText("Layout viewer (DEF / GDS)")).toBeTruthy();
    expect(screen.getByText(/3D is unavailable: this browser returned no usable WebGL context/)).toBeTruthy();

    // 物理视图必须是两栏网格的兄弟而不是子节点：塞进结果列里时，固定宽度的
    // 层面板会把 WebGL 画布挤到几十像素，看起来像渲染失败，实际是布局没给地方。
    const physical = screen.getByTestId("orfs-physical");
    const splitGrid = physical.parentElement!.querySelector(".orfs-run-summary");
    expect(splitGrid).not.toBeNull();
    expect(splitGrid!.contains(physical)).toBe(false);
    expect(physical.parentElement).toBe(splitGrid!.parentElement);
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

  it("submits the selected revision file path together with the bound scope", async () => {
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
      design_id: designId, revision_id: revisionId, top: "fifo", rtl_path: "rtl/fifo.sv",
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
