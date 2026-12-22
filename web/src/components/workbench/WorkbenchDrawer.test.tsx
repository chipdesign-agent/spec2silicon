/**
 * 任务提交工作区抽屉：可提交流程只能来自服务端目录。
 *
 * 钉住的可信度口径：
 * - 没有工作区就不渲染任何提交入口，不猜空间；
 * - workflow-profiles 为空时如实说明「没有可提交的流程」，绝不摆假按钮；
 * - Run 绑定不可变 Revision，没有版本时禁用提交并写明原因；
 * - 用途 chip 与阶段链逐字来自 profile.stages，未登记的 kind 要现身；
 * - 提交带幂等键，成功后跳到真实 Run 页面，抽屉自身不判读结论。
 */
import { fireEvent, render, screen, within } from "@testing-library/react";
import { useLocation } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { EnterpriseClient, RegistryEntryViewV3, SessionV3 } from "../../api/enterprise";
import type { EnterpriseSessionState } from "../../hooks/useEnterpriseSession";
import type { WorkspaceScope } from "../../lib/workspaceLink";
import { createWrapper } from "../../testUtils";
import { WorkbenchDrawer } from "./WorkbenchDrawer";

const SCOPE: WorkspaceScope = { tenant: "acme", project: "widget", workspace: "flow" };
const ROOT = "/workspaces/acme/widget/flow";
const DESIGN_ID = "d".repeat(32);
const REVISION_ID = "b".repeat(32);

const SESSION_DATA = {
  subject: "user:alice", kind: "user", display_name: "Alice", issuer: "fixture",
  via: "session", expires_at: null, csrf_token: "csrf", roles: [], spaces: [],
} as unknown as SessionV3;

const SESSION: EnterpriseSessionState = {
  data: SESSION_DATA,
  error: null,
  loading: false,
  refresh: vi.fn(),
  needsLogin: false,
  spaces: [],
  login: vi.fn(),
  signOut: vi.fn(),
};

interface CatalogOptions {
  designs?: { design_id: string; display_name: string }[];
  revisions?: { design_revision_id: string; seq: number; top_module: string }[];
  profiles?: {
    workflow_id: string; version: number;
    stages: { stage_id: string; kind: string }[]; edges: never[];
  }[];
  defaultResources?: { cpus: number; memory_mib: number; timeout_s: number } | null;
  runs?: { run_id: string; state: string }[];
  registry?: RegistryEntryViewV3[];
}

/** 注册条目夹具：只造界面会读的字段，健康与批准状态由用例显式给。 */
function entry(overrides: Partial<RegistryEntryViewV3> = {}): RegistryEntryViewV3 {
  return {
    entry_id: "verilator-local", kind: "tool", source_kind: "open_source", ecosystem: "verilator",
    transport: "docker", tenant: "acme", project: "widget", display_name: "Verilator (project)",
    description: "", priority: 100, status: "enabled", current_revision: 1,
    revision: {
      revision: 1, adapter: "verilator", parser: "lint-text", adapter_approved: true,
      schema_digest: null, command_name: "verilator", image_digest: null, endpoint_ref: null,
      has_secret: false, capabilities: [{ stage: "lint", native_report: "lint.txt", equivalence_class: "lint-text", signoff: false, formal_tasks: [] }],
      params: [], note: "", created_by: "user:alice", created_at: "2026-12-01T00:00:00Z",
    },
    health: { state: "healthy", effective_state: "healthy", detail: "probe ok", source: "external_probe", checked_at: "2026-12-14T00:00:00Z", expires_at: "2026-12-15T00:00:00Z", expired: false },
    created_by: "user:alice", created_at: "2026-12-01T00:00:00Z", updated_at: "2026-12-01T00:00:00Z",
    ...overrides,
  } as RegistryEntryViewV3;
}

function fakeClient(options: CatalogOptions = {}) {
  const designs = options.designs ?? [{ design_id: DESIGN_ID, display_name: "FIFO" }];
  const revisions = options.revisions ?? [{ design_revision_id: REVISION_ID, seq: 3, top_module: "fifo" }];
  const profiles = options.profiles ?? [
    { workflow_id: "EDA_PROFILE", version: 1, stages: [
      { stage_id: "s0", kind: "lint" }, { stage_id: "s1", kind: "simulation" }], edges: [] },
    { workflow_id: "ADVANCED_RELEASE", version: 2, stages: [
      { stage_id: "s0", kind: "lint" }, { stage_id: "s1", kind: "simulation" },
      { stage_id: "s2", kind: "formal" }, { stage_id: "s3", kind: "synthesis" },
      { stage_id: "s4", kind: "netlist" }], edges: [] },
  ];
  const submit = vi.fn(async () => ({ run: { run_id: "run-77" }, created: true }));
  const workspace = {
    designs: async () => ({ items: designs }),
    revisions: async () => ({ items: revisions, next_before_seq: null }),
    profiles: async () => ({
      items: profiles,
      default_resources: options.defaultResources === null ? undefined : (options.defaultResources
        ?? { cpus: 2, memory_mib: 2048, timeout_s: 600 }),
    }),
    runs: async () => ({ items: options.runs ?? [], next_cursor: null, filters: {} }),
    orfsRuns: async () => [],
    optimizationActivity: async () => ({ items: [] }),
    notifications: async () => ({ items: [] }),
    taskResources: async () => ({ source: "scheduler_leases", observed_at: "2026-12-15T00:00:00Z",
      workspace_allocated: { concurrent: 0, cpus: 0, memory_mib: 0 }, hosts: [], runtime_metrics_available: false }),
    submit,
  };
  const registry = options.registry ?? [];
  return {
    client: {
      workspace: () => workspace,
      ide: () => ({}),
      registryEntries: async () => ({ items: registry, total: registry.length }),
    } as unknown as EnterpriseClient,
    submit,
  };
}

function renderDrawer(client: EnterpriseClient, scope: WorkspaceScope | null, onClose = vi.fn()) {
  const Wrapper = createWrapper({ scope, session: SESSION, client, initialPath: "/start", lang: "en" });
  function Probe() {
    const location = useLocation();
    // 用 span：<output> 的隐式 ARIA role 就是 status，会和工作区自身的状态提示撞车。
    return <span data-testid="probe">{location.pathname}</span>;
  }
  render(
    <Wrapper>
      <WorkbenchDrawer open onClose={onClose} />
      <Probe />
    </Wrapper>,
  );
  if (scope) fireEvent.click(screen.getByRole("button", { name: "New run" }));
  return onClose;
}

beforeEach(() => {
  window.localStorage.clear();
});

describe("WorkbenchDrawer", () => {
  it("renders nothing while closed so it never competes with the page underneath", () => {
    const { client } = fakeClient();
    const Wrapper = createWrapper({ scope: SCOPE, session: SESSION, client, lang: "en" });
    render(<Wrapper><WorkbenchDrawer open={false} onClose={vi.fn()} /></Wrapper>);
    expect(screen.queryByRole("region", { name: "Workbench" })).toBeNull();
  });

  it("states there is no workspace instead of guessing one", () => {
    const { client } = fakeClient();
    renderDrawer(client, null);
    expect(screen.getByRole("status").textContent).toMatch(/never guesses which space/);
    expect(screen.queryByText("Submit run")).toBeNull();
  });

  it("reports an empty server catalog instead of showing placeholder flows", async () => {
    const { client } = fakeClient({ profiles: [] });
    renderDrawer(client, SCOPE);
    expect(await screen.findByText(/nothing to submit/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Submit run" })).toBeNull();
    // 实现区同样如实为空，不拿 Vivado/DC 这类没装的工具占位。
    expect(screen.getByText(/only implementation entry/i)).toBeTruthy();
  });

  it("blocks submission and explains why when the design has no committed revision", async () => {
    const { client } = fakeClient({ revisions: [] });
    renderDrawer(client, SCOPE);
    expect(await screen.findByText(/immutable revision/)).toBeTruthy();
    const buttons = await screen.findAllByRole("button", { name: "Submit run" });
    expect(buttons.every((button) => (button as HTMLButtonElement).disabled)).toBe(true);
  });

  it("derives purpose chips and the stage chain from the server stage list only", async () => {
    const { client } = fakeClient();
    renderDrawer(client, SCOPE);
    const advance = await screen.findByText("ADVANCED_RELEASE@2");
    const item = advance.closest("li") as HTMLElement;
    expect(within(item).getByText("lint → simulation → formal → synthesis → netlist")).toBeTruthy();
    const chips = within(within(item).getByRole("list", { name: "What this flow runs" }));
    expect(chips.getAllByRole("listitem").map((li) => li.textContent))
      .toEqual(["Lint", "Simulation", "Formal", "Synthesis", "Netlist / schematic"]);
    expect(within(item).getByText("2 CPU · 2048 MiB · 600s")).toBeTruthy();
  });

  it("lists stage kinds the UI does not know rather than swallowing them", async () => {
    const { client } = fakeClient({ profiles: [
      { workflow_id: "FUTURE", version: 1, stages: [{ stage_id: "s0", kind: "emulation" }], edges: [] },
    ] });
    renderDrawer(client, SCOPE);
    expect(await screen.findByText(/Stages this UI does not know yet: emulation/)).toBeTruthy();
  });

  it("submits with an idempotency key and leaves the run page to report the result", async () => {
    const { client, submit } = fakeClient();
    const onClose = renderDrawer(client, SCOPE);
    // 先等两个下拉都落到真实选项：设计/版本还没定型时提交按钮本就是禁用的，
    // 在竞态里抓按钮会让这条用例只测到「还没加载完」。
    await screen.findByDisplayValue("FIFO");
    await screen.findByDisplayValue("r3 · fifo");
    const launchers = screen.getAllByRole("button", { name: "Submit run" }) as HTMLButtonElement[];
    expect(launchers.length).toBeGreaterThan(0);
    const button = launchers[0] as HTMLButtonElement;
    expect(button.disabled).toBe(false);
    fireEvent.click(button);
    expect(await screen.findByText("Submitting…")).toBeTruthy();
    await vi.waitFor(() => expect(submit).toHaveBeenCalledTimes(1));
    const [designId, body, key] = submit.mock.calls[0] as unknown as [string, Record<string, unknown>, string];
    expect(designId).toBe(DESIGN_ID);
    expect(body).toMatchObject({
      design_revision_id: REVISION_ID,
      profile: "EDA_PROFILE",
      profile_version: 1,
      top_module: "fifo",
      resources: { cpus: 2, memory_mib: 2048, timeout_s: 600 },
      accept_clamp: true,
    });
    expect(typeof key).toBe("string");
    await vi.waitFor(() => expect(screen.getByTestId("probe").textContent)
      .toBe("/workspaces/acme/widget/flow/runs/run-77"));
    expect(onClose).toHaveBeenCalled();
  });

  it("closes on Escape because it is a modal-style workspace", async () => {
    const { client } = fakeClient();
    const onClose = renderDrawer(client, SCOPE);
    await screen.findByText("EDA_PROFILE@1");
    fireEvent.keyDown(window, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("states plainly that the project has no registered tools and where to add one", async () => {
    const { client } = fakeClient({ registry: [] });
    renderDrawer(client, SCOPE);
    const title = await screen.findByText("Registered EDA tools");
    const details = title.closest("details") as HTMLElement;
    // 摘要行先给出真实计数，展开前就知道「一条都没有」。
    expect(within(details).getByText(/^0 entries · 0 enabled · 0 healthy · 0 routable/)).toBeTruthy();
    expect(details.hasAttribute("open")).toBe(false);
    fireEvent.click(details.querySelector("summary") as HTMLElement);
    expect(await screen.findByText(/Nothing is registered for this project/)).toBeTruthy();
    expect(screen.getByRole("link", { name: "Open EDA Tools" }).getAttribute("href")).toBe("/settings/providers");
    expect(screen.getByText(/To add a tool: register it in the Registry/)).toBeTruthy();
    // auth 模式在测试环境探测不到：必须说明写入门禁，而不是摆一个必然失败的按钮。
    expect(screen.getByText(/Registry writes are not offered/)).toBeTruthy();
    expect(screen.getByText(/not evidence/)).toBeTruthy();
  });

  it("shows each registered entry with its routing verdict", async () => {
    const { client } = fakeClient({ registry: [
      entry(),
      entry({ entry_id: "yosys-local", display_name: "Yosys", status: "disabled" }),
      entry({ entry_id: "sby-local", display_name: "SymbiYosys",
        revision: { ...entry().revision, adapter_approved: false, capabilities: [
          { stage: "formal", native_report: "status", equivalence_class: "sby-status", signoff: false, formal_tasks: [] },
        ] } }),
    ] });
    renderDrawer(client, SCOPE);
    const title = await screen.findByText("Registered EDA tools");
    const details = title.closest("details") as HTMLElement;
    fireEvent.click(details.querySelector("summary") as HTMLElement);
    expect(await screen.findByText("Verilator (project)")).toBeTruthy();
    // disabled 不进 enabled/healthy/routable 计数；未批准 adapter 的条目不算可路由。
    expect(within(details).getByText(/^3 entries · 2 enabled · 2 healthy · 1 routable/)).toBeTruthy();
    expect(screen.getByText(/disabled, never routed/)).toBeTruthy();
    expect(screen.getByText(/adapter\/parser not approved/)).toBeTruthy();
    expect(screen.getByText(/Stages covered: lint, formal/)).toBeTruthy();
  });

  it("links the canvas of the selected design from the drawer footer", async () => {
    const { client } = fakeClient();
    renderDrawer(client, SCOPE);
    await screen.findByDisplayValue("FIFO");
    const canvas = screen.getByRole("link", { name: "Design canvas" });
    expect(canvas.getAttribute("href")).toBe(`${ROOT}/designs/${DESIGN_ID}/canvas`);
    expect(screen.getByRole("link", { name: "Physical design" }).getAttribute("href"))
      .toBe(`${ROOT}/designs/${DESIGN_ID}/implementation`);
  });
});
