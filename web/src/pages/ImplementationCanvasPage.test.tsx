/**
 * ImplementationCanvasPage：流程与环境一律以后端为准，读不到就明说。
 *
 * 这一组断言钉住三条可信度口径：
 * 1. 后端没有登记流程时，页面不得展示任何前端硬编码的厂商流程（Vivado /
 *    Design Compiler 等在本部署里并未安装，摆出来等于假按钮）；
 * 2. flows 端点失败必须显示可见错误，而不是回退到内置清单；
 * 3. 环境清单的**来源**与**故障**必须可见：503 不能与"没有环境"长得一样，
 *    内置示例必须带占位说明。
 */
import { fireEvent, render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router-dom";

import { ApiError } from "../api/shared";
import type { IdeVerificationClient } from "../api/ideVerification";
import type { WorkspaceClient } from "../api/workspace";
import { I18nProvider } from "../i18n/I18nContext";
import { ImplementationCanvasPage } from "./ImplementationCanvasPage";

vi.mock("../components/design/DesignShell", () => ({
  DesignShell: ({ children, actions, designError }: {
    children: ReactNode;
    actions?: ReactNode;
    designError?: unknown;
  }) => (
    <div>{actions}{children}{designError ? <div data-testid="design-error" /> : null}</div>
  ),
}));

vi.mock("../components/orfs/OrfsRunPanel", () => ({
  OrfsRunPanel: ({ workspace }: { workspace: { flows: (onSetup: () => void) => ReactNode } }) => (
    <div data-testid="orfs-panel">{workspace.flows(() => undefined)}</div>
  ),
}));

const FLOW = {
  flow_id: "asic-orfs",
  display_name: "ASIC OpenROAD Flow (ORFS)",
  domain: "asic",
  version: 1,
  description: "Yosys synthesis → OpenROAD physical design",
  stages: [
    { stage_id: "synth", kind: "synthesis", tool_category: "synthesis", tool_target: "asic", description: "Yosys" },
    { stage_id: "backend", kind: "openroad", tool_category: "place_and_route", tool_target: "asic", description: "OpenROAD" },
  ],
};

// 假 API 返回的必须是**解析后的视图**（`tools` 已摊平），而不是线上原始形状
// （`toolchain.tools`）：`implementationEnvironments()` 的返回值由契约层保证，
// 页面不对它再做二次防御，喂错形状等于测了一个不存在的接口。
const environment = {
  environment_id: "cda-eda-simulation",
  name: "CDA EDA Simulation Environment",
  description: "Verilator simulation + cocotb",
  runtime_type: "docker",
  tools: [{ name: "verilator", version: "5.050" }],
  capability_bindings: ["verilator"],
  status: "active",
};

function fakeApi(options: {
  flows?: unknown;
  flowsError?: unknown;
  environments?: unknown;
  environmentsError?: unknown;
} = {}): WorkspaceClient {
  return {
    implementationRunSetup: async () => ({
      flow_id: "asic-orfs", version: 1, source: "project", form: "orfs", available: true,
    }),
    implementationFlows: async () => {
      if (options.flowsError) throw options.flowsError;
      return options.flows ?? { flows: [FLOW], total: 1, source: "builtin_registry" };
    },
    implementationEnvironments: async () => {
      if (options.environmentsError) throw options.environmentsError;
      return options.environments ?? { environments: [environment], total: 1, source: "mysql" };
    },
  } as unknown as WorkspaceClient;
}

/**
 * `ide.design` 是页面为了「设计还在不在」显式加的一次读取：flows/environments 都是
 * 空间级资源，设计 id 失效也照样 200，只有按设计提交的 ORFS run 会 404。
 */
function fakeIde(options: { designError?: unknown } = {}): never {
  return {
    design: async () => {
      if (options.designError) throw options.designError;
      return { body: { design_id: "d".repeat(32), top_module: "fifo", head_revision_id: null } };
    },
  } as never;
}

function renderPage(api: WorkspaceClient, ide: never = fakeIde(), vf?: IdeVerificationClient) {
  return render(
    <I18nProvider initialLang="en">
      <MemoryRouter>
      <ImplementationCanvasPage
        designId={"d".repeat(32)}
        api={api}
        ide={ide}
        vf={vf}
        root="/workspaces/tenant/project/main"
      />
      </MemoryRouter>
    </I18nProvider>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

it("renders only the flows the backend registered", async () => {
  renderPage(fakeApi());
  const name = await screen.findByText("ORFS");
  expect(name.getAttribute("title")).toBe("ASIC OpenROAD Flow (ORFS)");
  expect(await screen.findByText("ASIC · v1 · Project default")).toBeTruthy();
  expect(screen.queryByText("Yosys synthesis → OpenROAD physical design")).toBeNull();
  expect(screen.getByText("Synthesis").getAttribute("title")).toBe("Yosys");
  expect(screen.getByRole("button", { name: "Run Setup" })).toBeTruthy();
});

it("shows an empty flow list instead of hardcoded vendor flows", async () => {
  renderPage(fakeApi({ flows: { flows: [], total: 0, source: "builtin_registry" } }));
  expect(await screen.findByText("No implementation flows available.")).toBeTruthy();
  for (const phantom of [
    "FPGA Vivado (Synthesis → Bitstream)",
    "ASIC Synopsys (DC → FC → PrimeTime)",
    "FPGA Open-Source (Yosys + nextpnr)",
  ]) {
    expect(screen.queryByText(phantom)).toBeNull();
  }
  expect(screen.queryByText(/Vivado/i)).toBeNull();
});

it("reports a flow catalog failure instead of falling back to baked-in data", async () => {
  renderPage(fakeApi({ flowsError: new Error("HTTP 503 registry offline") }));
  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toContain("Implementation flows could not be read");
  expect(alert.textContent).toContain("HTTP 503 registry offline");
  expect(screen.queryByText(/Vivado/i)).toBeNull();
  expect(screen.queryByText("No implementation flows available.")).toBeNull();
});

it("keeps other flows collapsed and lists them when requested", async () => {
  renderPage(fakeApi({ flows: { flows: [
    FLOW, { ...FLOW, flow_id: "asic-alternate", display_name: "Alternate implementation" },
  ], total: 2 } }));
  await screen.findByText("ORFS");
  const summary = await screen.findByText(/Other flows/);
  expect(screen.queryByText("Alternate implementation")).toBeNull();
  fireEvent.click(summary);
  expect(await screen.findByText("Alternate implementation")).toBeTruthy();
  expect(screen.getAllByRole("button", { name: "Run Setup" })).toHaveLength(1);
});

it("rejects a malformed flow payload rather than rendering half of it", async () => {
  renderPage(fakeApi({ flowsError: new Error("Invalid implementation payload: flow is missing stages") }));
  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toContain("flow is missing stages");
});

it("shows a visible error when the environment registry is unavailable", async () => {
  renderPage(fakeApi({ environmentsError: new Error("HTTP 503 执行环境注册表不可用（STORAGE_BACKEND_ERROR）") }));
  fireEvent.click(await screen.findByText("Execution Environments", { exact: false }));

  const alerts = await screen.findAllByRole("alert");
  const alert = alerts.find((node) => node.textContent?.includes("Execution environments are unavailable"));
  expect(alert?.textContent).toContain("HTTP 503");
  // 读不到清单时不能冒充"没有环境"，也不能展示任何来源徽标。
  expect(screen.queryByTestId("env-source")).toBeNull();
  expect(screen.queryByText("CDA EDA Simulation Environment")).toBeNull();
});

it("keeps an unconfigured commercial flow visible without a launch action", async () => {
  renderPage(fakeApi({ flows: {
    flows: [{ ...FLOW, flow_id: "fpga-vivado", display_name: "Vivado implementation", domain: "fpga" }],
    total: 1, source: "builtin_registry",
  } }));
  fireEvent.click(await screen.findByText(/Other flows/));
  const flow = (await screen.findByText("Vivado implementation")).closest("li");
  expect(flow?.querySelector("button")).toBeNull();
  expect(await screen.findByTitle("Requires a probed and approved EDA Provider for Vivado")).toBeTruthy();
});

it("reports confirmed provider tools without exposing an unsupported launcher", async () => {
  const vf = {
    edaProviders: async () => ({ items: [{
      provider_id: "remote-fpga", provider_version_id: "version", status: "active",
      granted_stages: ["synthesis"], source_probe_id: "probe",
    }], truncated: false }),
    edaProvider: async () => ({ body: {
      status: "active", source_probe_id: "probe", granted_stages: ["synthesis"],
      connection: { probe_id: "probe", state: "passed", findings: { transport: "http" } },
      facts: { license_available: true },
      tools: [{ name: "Vivado", license: "available", adapter: "adapter", parser: "parser", stages: ["synthesis"] }],
      approved_adapters: [["adapter", "parser"]],
    } }),
  } as unknown as IdeVerificationClient;
  renderPage(fakeApi({ flows: {
    flows: [{ ...FLOW, flow_id: "fpga-vivado", display_name: "Vivado implementation", domain: "fpga" }],
    total: 1, source: "builtin_registry",
  } }), fakeIde(), vf);
  fireEvent.click(await screen.findByText(/Other flows/));
  expect(await screen.findByTitle("Provider tools confirmed · Full-flow launcher unavailable")).toBeTruthy();
  expect(screen.getByText("Vivado implementation").closest("li")?.querySelector("button")).toBeNull();
});

it("labels database-backed environments as platform facts", async () => {
  renderPage(fakeApi());

  expect(screen.queryByTestId("env-source")).toBeNull();
  fireEvent.click(await screen.findByText("Execution Environments"));
  expect((await screen.findByTestId("env-source")).textContent).toBe("Platform database");
  expect(screen.getByText("CDA EDA Simulation Environment")).toBeTruthy();
  // 工具名与版本直接来自后端 toolchain，不做任何补全。
  expect(screen.getByText(/verilator 5\.050/)).toBeTruthy();
  expect(screen.queryByText(/placeholders/)).toBeNull();
});

it("marks built-in examples as placeholders instead of registered environments", async () => {
  renderPage(fakeApi({ environments: { environments: [environment], total: 1, source: "builtin_empty" } }));

  fireEvent.click(await screen.findByText("Execution Environments"));
  expect((await screen.findByTestId("env-source")).textContent).toBe("Built-in example");
});

it("says so explicitly when the registry reports no environments", async () => {
  renderPage(fakeApi({ environments: { environments: [], total: 0, source: "mysql" } }));

  fireEvent.click(await screen.findByText("Execution Environments"));
  expect(await screen.findByText("No execution environments reported.")).toBeTruthy();
  expect(screen.queryByText(/Execution environments are unavailable/)).toBeNull();
});

/**
 * 设计 id 失效（深链残留、设计被删、换了一套后端数据）时，flows/environments 依然是
 * 200 —— 只有按设计提交的 ORFS run 会 404。留着一个点了必然失败的提交面板等于骗人。
 */
it("hides the ORFS submit panel once the design itself is gone", async () => {
  renderPage(fakeApi(), fakeIde({ designError: new ApiError(404, "RESOURCE_NOT_FOUND", "no such design", null) }));

  // 流程目录照常展示：它是空间级事实，不因某个设计消失而失效。
  expect(await screen.findByText("ORFS")).toBeTruthy();
  expect(screen.queryByTestId("orfs-panel")).toBeNull();
  expect(screen.getByTestId("design-error")).toBeTruthy();
});

it("keeps the submit panel and stays quiet when the design reads fine", async () => {
  renderPage(fakeApi());

  expect(await screen.findByText("ORFS")).toBeTruthy();
  expect(screen.getByTestId("orfs-panel")).toBeTruthy();
  expect(screen.queryByTestId("design-error")).toBeNull();
});

/** 503 不代表设计没了：不能因此把提交入口收掉。 */
it("keeps the submit panel for a transient design read failure", async () => {
  renderPage(fakeApi(), fakeIde({ designError: new ApiError(503, "NOT_INSTALLED", "tool unavailable", null) }));

  expect(await screen.findByTestId("orfs-panel")).toBeTruthy();
  expect(screen.getByTestId("design-error")).toBeTruthy();
});
