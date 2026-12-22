/**
 * /settings/profiles 的可写那一半：Simulator Profile 管理面板。
 *
 * 要钉住的边界：配方只能来自服务端批准目录、写入一律带刚读到的 profile ETag、
 * 相同正文的重复提交由幂等键/去重兜住、没有 ETag 时只说明不发请求。
 */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { expect, it, vi } from "vitest";

import { createEnterpriseClient } from "../../api/enterprise";
import { bindIdeVerification } from "../../api/ideVerification";
import { SimulatorProfileManager } from "./SimulatorProfileManager";

const scope = { tenant: "tenant", project: "project", workspace: "main" };
const apiRoot = `/api/v3/workspaces/${scope.tenant}/${scope.project}/${scope.workspace}`;
const profilesUrl = `${apiRoot}/simulator-profiles`;
const profileId = "4".repeat(32);
const catalogueUrl = `${apiRoot}/simulator-catalogue?include_experimental=true`;
const sum = (char: string) => `sha256:${char.repeat(64)}`;

const profileRow = {
  schema: 1, profile_id: profileId, name: "verilator-default", display_name: "Verilator (default)",
  description: "workspace default", status: "active", availability: "ready",
  default_version: 2, head_version: 3, version: 1, checksum: sum("1"),
  created_at: "2026-12-01T10:00:00Z", created_by: "user:fixture",
  updated_at: "2026-12-03T10:00:00Z", updated_by: "user:fixture",
};

const otherRow = { ...profileRow, profile_id: "5".repeat(32), name: "ghdl-oss", display_name: "GHDL", status: "disabled", availability: "unknown" };

const catalogueBody = {
  schema: 1,
  items: [
    { catalogue_profile_id: "verilator-cocotb", display_name: "Verilator + Cocotb", simulator: "verilator",
      experimental: false, local_runnable: true, trace_formats: ["vcd", "fst"], coverage: true,
      top_level_lang: "verilog", hdl_standards: ["verilog-2005", "systemverilog-2017"], description: "approved combination",
      digest: sum("2"), availability: "ready" },
    { catalogue_profile_id: "ghdl-oss", display_name: "GHDL", simulator: "ghdl", experimental: true,
      local_runnable: false, trace_formats: [], coverage: false, top_level_lang: "vhdl",
      hdl_standards: ["vhdl-2008"], description: "no local binary", digest: sum("3"), availability: "unknown" },
  ],
};

const versionRows = [
  { schema: 1, profile_version_id: "6".repeat(32), profile_id: profileId, version: 1, simulator: "verilator",
    hdl_standard: "verilog-2005", trace_format: "vcd", coverage: false, stages: ["simulation"], status: "active",
    local_runnable: true, message: "first", created_by: "user:fixture", created_at: "2026-12-01T10:00:00Z", checksum: sum("4") },
  { schema: 1, profile_version_id: "7".repeat(32), profile_id: profileId, version: 2, simulator: "verilator",
    hdl_standard: "systemverilog-2017", trace_format: "fst", coverage: true, stages: ["simulation", "lint"], status: "active",
    local_runnable: true, message: "default now", created_by: "user:fixture", created_at: "2026-12-02T10:00:00Z", checksum: sum("5") },
  { schema: 1, profile_version_id: "8".repeat(32), profile_id: profileId, version: 3, simulator: "verilator",
    hdl_standard: "systemverilog-2017", trace_format: "none", coverage: false, stages: ["simulation"], status: "retired",
    local_runnable: false, message: "", created_by: "user:fixture", created_at: "2026-12-03T10:00:00Z", checksum: sum("6") },
];

const validationBody = {
  schema: 1, valid: true, simulator: "verilator", local_runnable: true, availability: "ready",
  catalogue_digest: sum("7"), errors: [],
  warnings: [{ code: "COVERAGE_UNTESTED", field: "coverage", message: "coverage collection was never exercised on this host" }],
  clamped: [{ field: "memory_mib", requested: 8192, approved: 4096, source: "workspace ceiling" }],
  capabilities: { stages: ["lint", "simulation"], trace_formats: ["vcd", "fst"], coverage: true },
};

function json(body: unknown, status = 200, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json", ...headers } });
}

type Overrides = (url: string, init: RequestInit) => Response | null;

function mount(options: { overrides?: Overrides; canManage?: boolean; withEtag?: boolean; compact?: boolean } = {}) {
  const canManage = options.canManage ?? true;
  const withEtag = options.withEtag ?? true;
  const respond = (url: string, init: RequestInit): Response => {
    const method = init.method ?? "GET";
    const override = options.overrides?.(url, init);
    if (override) {
      return override;
    }
    if (url === catalogueUrl) return json(catalogueBody);
    if (url === `${profilesUrl}?limit=50`) return json({ schema: 1, items: [profileRow, otherRow], next_cursor: null, has_more: false });
    if (url === `${profilesUrl}/${profileId}/versions?limit=20`) return json({ schema: 1, items: versionRows, next_cursor: null, has_more: false });
    if (url === `${profilesUrl}/preview` && method === "POST") return json(validationBody);
    if (url === profilesUrl && method === "POST") {
      return json({ schema: 1, created: true, profile: profileRow, version: versionRows[1], validation: validationBody });
    }
    if (url === `${profilesUrl}/${profileId}/versions` && method === "POST") {
      return json({ schema: 1, created: true, profile: profileRow, version: { ...versionRows[2], version: 4, status: "active" }, validation: validationBody });
    }
    if (url === `${profilesUrl}/${profileId}/validate`) return json({ ...validationBody, valid: false });
    if (url.startsWith(`${profilesUrl}/${profileId}/validate?version=`)) return json(validationBody);
    if (url === `${profilesUrl}/${profileId}` && method === "GET") {
      return json({ ...profileRow, default_version_view: { ...versionRows[1] } }, 200,
        withEtag ? { ETag: '"prof-3"' } : {});
    }
    if (url === `${profilesUrl}/${profileId}` && method === "PATCH") {
      const patch = JSON.parse(String(init.body)) as { status?: string; default_version?: number };
      return json({ ...profileRow, status: patch.status ?? profileRow.status,
        default_version: patch.default_version ?? profileRow.default_version }, 200, { ETag: '"prof-4"' });
    }
    if (/^\/api\/v3\/.*\/simulator-profiles\/[0-9a-f]+\/versions\/\d+$/.test(url) && method === "PATCH") {
      return json({ ...versionRows[1], status: "retired" });
    }
    throw new Error(`unhandled ${method} ${url}`);
  };
  const fetchImpl = vi.fn<typeof fetch>(async (input, init = {}) => {
    const url = String(input);
    if (init.signal?.aborted) throw new DOMException("aborted", "AbortError");
    return respond(url, init);
  });
  const vf = bindIdeVerification(createEnterpriseClient({ fetchImpl }).ide(scope).request, scope);
  render(<MemoryRouter><SimulatorProfileManager vf={vf} canManage={canManage} compact={options.compact} /></MemoryRouter>);
  const requests = () => fetchImpl.mock.calls.map((entry) => ({
    url: String(entry[0]),
    init: (entry[1] ?? {}) as RequestInit,
    headers: new Headers((entry[1] ?? {}).headers as Record<string, string>),
  }));
  const find = (method: string, url: string) => requests().find((entry) => (entry.init.method ?? "GET") === method && entry.url === url);
  return { fetchImpl, requests, find };
}

it("keeps compact configuration sections separate and offers a concise retry for missing routes", async () => {
  mount({ compact: true, overrides: (url) => url === catalogueUrl
    ? json({ code: "HTTP_ERROR", message: "Not Found" }, 404) : null });
  await waitFor(() => expect(screen.getByRole("alert").textContent).toContain("404"));
  expect(screen.queryByRole("heading", { name: "New Profile" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "New Profile" }));
  expect(screen.getByLabelText("Profile Name")).toBeTruthy();
  expect(screen.queryByRole("heading", { name: "Profiles in this workspace" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Catalogue" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Supported Simulators" }));
  expect(screen.getByRole("dialog", { name: "Supported Simulators" })).toBeTruthy();
});

async function opened(options: { overrides?: Overrides; canManage?: boolean; withEtag?: boolean } = {}) {
  const harness = mount(options);
  await waitFor(() => expect(screen.getAllByText("Verilator (default)").length).toBeGreaterThan(0));
  // 表里有两条 profile，只能按行内文本定位要打开的那一条。
  const row = screen.getByText(/verilator-default ·/).closest("tr") as HTMLElement;
  fireEvent.click(within(row).getByRole("button", { name: "Open" }));
  await waitFor(() => expect(screen.getByText("ETag")).toBeTruthy());
  return harness;
}

async function pickEntry(name = "Verilator + Cocotb") {
  const select = screen.getByLabelText("Simulator") as HTMLSelectElement;
  fireEvent.change(select, { target: { value: catalogueBody.items.find((item) => item.display_name === name)?.catalogue_profile_id ?? "" } });
}

it("lists only what the workspace already has and never invents a recipe", async () => {
  mount();
  await waitFor(() => expect(screen.getAllByText("Verilator (default)").length).toBeGreaterThan(0));
  expect(screen.getByText(/verilator-default · 4{20}…/)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Supported Simulators" }));
  // 目录与已有 profile 都叫 GHDL：断言必须区分行与条目。
  const catalogEntry = screen.getAllByText("GHDL")
    .map((node) => node.closest("li"))
    .find((node): node is HTMLLIElement => node !== null) as HTMLLIElement;
  expect(within(catalogEntry).getByText("Experimental")).toBeTruthy();
  // 目录条目自带可用性判定，页面不得把它读成「能跑」。
  expect(within(catalogEntry).getByText("Not supported by recipe")).toBeTruthy();
  expect(within(catalogEntry).queryByText("Local availability")).toBeNull();
  const available = screen.getByRole("heading", { name: "Verilator + Cocotb" }).closest("li")!;
  expect(within(available).getByText("Available")).toBeTruthy();
  expect(within(available).getByText("Supported by recipe")).toBeTruthy();
});

it("loads detail and immutable version rows when a profile is opened", async () => {
  await opened();
  expect(screen.getByText(/Selected: verilator-default/)).toBeTruthy();
  expect(screen.getByText(/"prof-3"/)).toBeTruthy();
  expect(screen.getByRole("heading", { name: "Versions" })).toBeTruthy();
  const versionsTable = (screen.getByText("default now").closest("table") ?? document.createElement("table")) as HTMLTableElement;
  expect(versionsTable.querySelectorAll("tbody tr")).toHaveLength(3);
  expect(screen.getByText("default now")).toBeTruthy();
});

it("checks a draft against the catalogue without writing anything", async () => {
  const { find, requests } = mount();
  await waitFor(() => expect(screen.getAllByText("Verilator (default)").length).toBeGreaterThan(0));
  await pickEntry();
  fireEvent.click(screen.getByText("Advanced Settings"));
  fireEvent.change(screen.getByLabelText("Memory (MiB)"), { target: { value: "8192" } });
  fireEvent.click(screen.getByRole("button", { name: "Check Configuration" }));
  await waitFor(() => expect(find("POST", `${profilesUrl}/preview`)).toBeTruthy());
  const spec = JSON.parse(String(find("POST", `${profilesUrl}/preview`)!.init.body)).spec;
  expect(spec.catalogue_profile_id).toBe("verilator-cocotb");
  // 必选的 simulation 必须出现在正文里。
  expect(spec.stages).toContain("simulation");
  expect(spec.resources.memory_mib).toBe(8192);
  await waitFor(() => expect(screen.getByText("Configuration is valid.")).toBeTruthy());
  // 被限制下来的资源逐条列出来源，不静默按小配置跑。
  const clamp = Array.from(document.querySelectorAll(".profile-admin-report li"))
    .find((item) => (item.textContent ?? "").includes("workspace ceiling"));
  expect(clamp?.textContent).toContain("memory_mib: requested 8192 → approved 4096 (source: workspace ceiling)");
  expect(screen.getByText(/coverage collection was never exercised/)).toBeTruthy();
  expect(requests().every((entry) => (entry.init.method ?? "GET") === "GET" || entry.init.method === "POST")).toBe(true);
  expect(find("PUT", profilesUrl)).toBeUndefined();
  expect(find("POST", profilesUrl)).toBeUndefined();
  fireEvent.change(screen.getByLabelText("CPU cores"), { target: { value: "4" } });
  expect(screen.queryByText("Configuration is valid.")).toBeNull();
});

it("refuses a name the server would reject before any request leaves the page", async () => {
  const { requests } = mount();
  await waitFor(() => expect(screen.getAllByText("Verilator (default)").length).toBeGreaterThan(0));
  fireEvent.click(screen.getByText("Advanced Settings"));
  fireEvent.change(screen.getByLabelText(/^Internal ID/), { target: { value: "Verilator Default" } });
  fireEvent.change(screen.getByLabelText("Profile Name"), { target: { value: "Verilator" } });
  await pickEntry();
  fireEvent.click(screen.getByRole("button", { name: "Create Profile" }));
  await waitFor(() => expect(screen.getByText(/must be lowercase, start with a letter/)).toBeTruthy());
  expect(requests().every((entry) => (entry.init.method ?? "GET") === "GET")).toBe(true);
});

it("creates a profile with an idempotency key and reports a replay instead of a second row", async () => {
  const { find } = mount({ overrides: (url, init) => {
    if (url === profilesUrl && (init.method ?? "GET") === "POST") {
      return json({ schema: 1, created: false, profile: profileRow, version: versionRows[1], validation: validationBody });
    }
    return null;
  } });
  await waitFor(() => expect(screen.getAllByText("Verilator (default)").length).toBeGreaterThan(0));
  fireEvent.click(screen.getByText("Advanced Settings"));
  fireEvent.change(screen.getByLabelText(/^Internal ID/), { target: { value: "verilator-2026" } });
  fireEvent.change(screen.getByLabelText("Profile Name"), { target: { value: "Verilator 2026" } });
  await pickEntry();
  fireEvent.click(screen.getByRole("button", { name: "Create Profile" }));
  await waitFor(() => expect(find("POST", profilesUrl)).toBeTruthy());
  const created = find("POST", profilesUrl)!;
  expect((created.headers.get("Idempotency-Key") ?? "").length).toBeGreaterThan(8);
  const body = JSON.parse(String(created.init.body));
  expect(body.name).toBe("verilator-2026");
  expect(body.display_name).toBe("Verilator 2026");
  expect(body.spec.catalogue_profile_id).toBe("verilator-cocotb");
  await waitFor(() => expect(screen.getByText(/Replayed the earlier create for the same name and body/)).toBeTruthy());
});

it("adds a version against the freshly read profile ETag", async () => {
  const { find } = await opened();
  await pickEntry();
  fireEvent.click(screen.getByRole("button", { name: "Add version" }));
  await waitFor(() => expect(find("POST", `${profilesUrl}/${profileId}/versions`)).toBeTruthy());
  expect(find("POST", `${profilesUrl}/${profileId}/versions`)!.headers.get("If-Match")).toBe('"prof-3"');
  const body = JSON.parse(String(find("POST", `${profilesUrl}/${profileId}/versions`)!.init.body));
  expect(body.set_default).toBe(true);
  expect(body.spec.stages).toContain("simulation");
  await waitFor(() => {
    expect(screen.getByText(/Added v4 \(checksum/)).toBeTruthy();
  });
});

it("moves the default pointer with a PATCH on the profile head", async () => {
  const { find } = await opened();
  fireEvent.click(screen.getAllByRole("button", { name: "Make default" })[0]!);
  await waitFor(() => expect(find("PATCH", `${profilesUrl}/${profileId}`)).toBeTruthy());
  const patch = find("PATCH", `${profilesUrl}/${profileId}`)!;
  expect(patch.headers.get("If-Match")).toBe('"prof-3"');
  expect(JSON.parse(String(patch.init.body))).toEqual({ schema: 1, default_version: 1 });
  await waitFor(() => expect(screen.getByText("Default version is now v1.")).toBeTruthy());
});

it("retires and reactivates a single version without touching the profile body", async () => {
  const { find } = await opened();
  // v3 已经被退役：那一行只能提「重新启用」，写回的是版本自己的状态。
  const rows = document.querySelectorAll("table.table tbody tr");
  const retiredRow = rows[rows.length - 1] as HTMLElement;
  expect(within(retiredRow).getByText("Reactivate")).toBeTruthy();
  fireEvent.click(within(retiredRow).getByRole("button", { name: "Reactivate" }));
  await waitFor(() => expect(find("PATCH", `${profilesUrl}/${profileId}/versions/3`)).toBeTruthy());
  expect(find("PATCH", `${profilesUrl}/${profileId}/versions/3`)!.headers.get("If-Match")).toBe('"prof-3"');
  await waitFor(() => expect(screen.getByText("Version v3 is now active.")).toBeTruthy());
});

it("says so when there is no fresh ETag instead of guessing one", async () => {
  await opened({ withEtag: false });
  expect(screen.getByText(/reload the profile before writing/)).toBeTruthy();
  expect(screen.getByRole("button", { name: "Add version" }).hasAttribute("disabled")).toBe(true);
  expect(screen.getByRole("button", { name: "Disable" }).hasAttribute("disabled")).toBe(true);
});

it("re-validates a stored version against this request's probes", async () => {
  const { find } = await opened();
  fireEvent.click(screen.getByRole("button", { name: "Re-validate default" }));
  await waitFor(() => expect(find("POST", `${profilesUrl}/${profileId}/validate`)).toBeTruthy());
  await waitFor(() => expect(screen.getByText(/Configuration is not valid/)).toBeTruthy());
  expect(screen.getByText(/re-checked against the live catalogue and host/)).toBeTruthy();

  fireEvent.click(screen.getAllByRole("button", { name: "Validate" })[0]!);
  await waitFor(() => expect(find("POST", `${profilesUrl}/${profileId}/validate?version=1`)).toBeTruthy());
});

it("gives a viewer the inventory but no controls that write", async () => {
  const { requests } = mount({ canManage: false });
  await waitFor(() => expect(screen.getByText("Your role can read simulator profiles but cannot create or change them.")).toBeTruthy());
  expect(screen.queryByRole("button", { name: "Create Profile" })).toBeNull();
  expect(screen.queryByLabelText("Simulator")).toBeNull();
  const row = screen.getByText(/verilator-default ·/).closest("tr") as HTMLElement;
  fireEvent.click(within(row).getByRole("button", { name: "Open" }));
  await waitFor(() => expect(screen.getByRole("button", { name: "Re-validate default" })).toBeTruthy());
  expect(screen.queryByRole("button", { name: "Disable" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Make default" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Reactivate" })).toBeNull();
  expect(requests().every((entry) => (entry.init.method ?? "GET") === "GET")).toBe(true);
});

it("lets a compact viewer browse and dismiss the drawer without editing", async () => {
  const { requests } = mount({ compact: true, canManage: false });
  const trigger = screen.getByRole("button", { name: "Supported Simulators" });
  fireEvent.click(trigger);
  const dialog = screen.getByRole("dialog");
  await within(dialog).findByText("approved combination");
  expect(within(dialog).queryByRole("button", { name: /Use This Simulator/ })).toBeNull();
  expect(screen.queryByRole("button", { name: "New Profile" })).toBeNull();
  expect(document.activeElement).toBe(within(dialog).getByText("Close"));
  fireEvent.keyDown(dialog, { key: "Escape" });
  expect(screen.queryByRole("dialog")).toBeNull();
  await waitFor(() => expect(document.activeElement).toBe(trigger));
  expect(requests().every(({ init }) => (init.method ?? "GET") === "GET")).toBe(true);
});

it("fills the draft from the drawer and cancels without saving", async () => {
  const { requests } = mount({ compact: true });
  fireEvent.click(screen.getByRole("button", { name: "New Profile" }));
  fireEvent.click(screen.getByRole("button", { name: "Supported Simulators" }));
  fireEvent.click(await screen.findByRole("button", { name: /Use This Simulator: Verilator/ }));
  expect(screen.queryByRole("dialog")).toBeNull();
  expect((screen.getByLabelText("Simulator") as HTMLSelectElement).value).toBe("verilator-cocotb");
  expect(screen.getByDisplayValue("Verilator + Cocotb Profile")).toBeTruthy();
  expect(screen.getByPlaceholderText("verilator-cocotb-profile")).toBeTruthy();
  await pickEntry("GHDL");
  expect(screen.getByDisplayValue("GHDL Profile")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
  fireEvent.click(screen.getByRole("button", { name: "New Profile" }));
  expect((screen.getByLabelText("Profile Name") as HTMLInputElement).value).toBe("");
  expect(requests().every(({ init }) => (init.method ?? "GET") === "GET")).toBe(true);
});

it("keeps compatible edits and explains incompatible workflow and format resets", async () => {
  const alternate = { ...catalogueBody.items[0], catalogue_profile_id: "alternate", display_name: "Alternate", availability: "unknown" };
  mount({ overrides: (url) => url === catalogueUrl ? json({ schema: 1, items: [...catalogueBody.items, alternate] }) : null });
  await screen.findByText("Alternate");
  await pickEntry();
  expect(screen.queryByLabelText(/schematic/i)).toBeNull();
  expect((screen.getByLabelText(/Simulation \(required\)/) as HTMLInputElement).disabled).toBe(true);
  fireEvent.change(screen.getByLabelText("Profile Name"), { target: { value: "Manual" } });
  fireEvent.change(screen.getByLabelText(/HDL Standard/), { target: { value: "systemverilog-2017" } });
  fireEvent.change(screen.getByLabelText(/Trace Format/), { target: { value: "vcd" } });
  fireEvent.click(screen.getByLabelText("Lint"));
  const coverage = screen.getByLabelText("Coverage") as HTMLInputElement;
  fireEvent.click(coverage);
  fireEvent.change(screen.getByLabelText("Simulator"), { target: { value: "alternate" } });
  expect(screen.getByDisplayValue("systemverilog-2017")).toBeTruthy();
  expect(screen.getByDisplayValue("vcd")).toBeTruthy();
  expect(coverage.checked).toBe(true);
  expect((screen.getByLabelText("Collect coverage") as HTMLInputElement).checked).toBe(true);
  await pickEntry("GHDL");
  expect(screen.getByDisplayValue("Manual")).toBeTruthy();
  expect(screen.getByDisplayValue("vhdl-2008")).toBeTruthy();
  expect(screen.getByDisplayValue("None")).toBeTruthy();
  expect(coverage.checked).toBe(false);
  expect(coverage.disabled).toBe(true);
  expect((screen.getByLabelText("Collect coverage") as HTMLInputElement).checked).toBe(false);
  expect((screen.getByLabelText("Lint") as HTMLInputElement).checked).toBe(true);
  expect(screen.getByText(/Trace Format reset to none.*coverage workflow disabled/)).toBeTruthy();
});

it.each(["not_ready", "unknown"])("keeps configuration validity separate from probe %s", async (availability) => {
  mount({ overrides: (url) => url === `${profilesUrl}/preview` ? json({ ...validationBody, availability }) : null });
  await screen.findByText("Verilator + Cocotb");
  await pickEntry();
  fireEvent.click(screen.getByRole("button", { name: "Check Configuration" }));
  await screen.findByText("Configuration is valid.");
  if (availability === "unknown") expect(screen.queryByText(/Local availability:/)).toBeNull();
  else expect(screen.getByText(/Local availability: Not Ready/)).toBeTruthy();
  expect((screen.getByRole("button", { name: "Create Profile" }) as HTMLButtonElement).disabled).toBe(false);
});

it("reports a deployment without simulator profiles as the missing tool it names", async () => {
  mount({ overrides: (url) => (url === `${profilesUrl}?limit=50`
    ? json({ code: "NOT_INSTALLED", message: "storage profile not enabled" }, 404)
    : null) });
  const notice = await screen.findByText("Simulator profiles is unavailable");
  expect(notice.closest("[role=alert]")?.textContent).toContain("No legacy fallback was used");
  // NOT_INSTALLED 是后端真实产出的工具码（ToolError）：必须说出工具缺失，
  // 但不能顺手把整个 v3 能力说成未部署。
  expect(notice.closest("[role=alert]")?.textContent).toContain("not installed in this deployment");
  expect(notice.closest("[role=alert]")?.textContent).not.toContain("is not enabled");
});
