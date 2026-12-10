/** ProjectDetailPage：真实计数、跨工作区聚合、If-Match 写入与失败不伪装成空数据。 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { expect, it, vi } from "vitest";

import { createEnterpriseClient, type SessionV3, type SpaceViewV3 } from "../api/enterprise";
import { IDE_MEDIA_TYPE, type IdeDesignView } from "../api/ideDesigns";
import type { EnterpriseSessionState } from "../hooks/useEnterpriseSession";
import type { LogicalRunView } from "../api/workspace";
import { I18nProvider } from "../i18n/I18nContext";
import { ProductSessionContext } from "../components/ProductSessionContext";
import { ProjectDetailPage } from "./ProjectDetailPage";

const tenant = "acme";
const project = "chip";
const projectPath = `/api/v3/projects/${tenant}/${project}`;
const workspacePath = `/api/v3/workspaces/${tenant}/${project}/main`;
const designId = "d".repeat(32);

interface Call {
  method: string;
  url: URL;
  headers: Headers;
  body: unknown;
}

function json(body: unknown, status = 200, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json", ...headers } });
}

function unexpected(call: Call): never {
  throw new Error(`Unexpected request: ${call.method} ${call.url.pathname}${call.url.search}`);
}

const space: SpaceViewV3 = {
  tenant,
  tenant_name: "Acme",
  project,
  project_name: "Chip Project",
  workspace: "main",
  workspace_name: "main",
  owner: null,
  visibility: "private",
  role: "developer",
};

const projectView = {
  schema: 1,
  tenant_id: tenant,
  project_id: project,
  display_name: "Chip Project",
  metadata: { description: "Tape-out candidate.", status: "active" },
  owner_subject: "user:owner",
  metadata_version: 3,
  design_count: 7,
  workspace_count: 2,
  created_at: "2026-01-01T00:00:00Z",
  updated_by: "user:owner",
  updated_at: "2026-01-02T00:00:00Z",
};

const design: IdeDesignView = {
  schema: 1,
  design_id: designId,
  design_key: "fifo",
  display_name: "FIFO",
  top_module: "fifo_top",
  status: "active",
  metadata: { description: "", category: "", tags: [], template_source: null },
  metadata_version: 1,
  draft_authority: "assets",
  head_revision_id: "b".repeat(32),
  head_seq: 2,
  created_by: "user:fixture",
  created_at: "2026-01-03T00:00:00Z",
  updated_at: "2026-01-04T00:00:00Z",
};

function run(runId: string, state: string): LogicalRunView {
  return {
    run_id: runId,
    scope: { tenant, project, workspace: "main" },
    design_id: designId,
    design_revision_id: "b".repeat(32),
    snapshot_hash: `sha256:${"a".repeat(64)}`,
    binding_checksum: `sha256:${"b".repeat(64)}`,
    workflow_id: "managed-simulation",
    workflow_version: 1,
    workflow_sha256: `sha256:${"c".repeat(64)}`,
    spec: {
      runtime_profile: "managed-eda",
      runtime_profile_version: 1,
      requested_resources: { cpus: 1, memory_mib: 1024, timeout_s: 60 },
      approved_resources: { cpus: 1, memory_mib: 1024, timeout_s: 60 },
    },
    state,
    generation: 1,
    created_at: "2026-01-05T00:00:00Z",
    manifest: null,
    finished_at: null,
  };
}

function overview() {
  return {
    designs: 7, revisions: 12, runs: 4, active_runs: 1, confirmed_passed: 2, confirmed_failed: 1, success_rate: 0.66,
    in_progress: [run("r".repeat(32), "RUNNING")],
    recent_failures: [run("f".repeat(32), "FAILED")],
    recent_results: [run("p".repeat(32), "PASSED")],
  };
}

const activities = {
  schema: 1,
  items: [{
    audit_id: 9, subject: "user:owner", action: "edit_project", target_type: "project", target_id: project,
    outcome: "success", context: { note: "not rendered" }, created_at: "2026-01-02T00:00:00Z",
  }],
};

function sessionState(role: "project_admin" | "developer" = "project_admin"): EnterpriseSessionState {
  const data: SessionV3 = {
    subject: "user:fixture",
    kind: "user",
    display_name: "Fixture User",
    issuer: "local",
    via: "local",
    expires_at: null,
    csrf_token: null,
    roles: [{ tenant, project, workspace: null, owner: null, level: "project", role }],
    spaces: [space],
  };
  return {
    data, error: null, loading: false, refresh: vi.fn(), needsLogin: false, spaces: [space],
    login: vi.fn(), signOut: vi.fn(),
  };
}

function mount(handler: (call: Call) => Response, role: "project_admin" | "developer" = "project_admin") {
  const calls: Call[] = [];
  const fetchImpl = vi.fn<typeof fetch>(async (input, init = {}) => {
    const url = new URL(String(input), "http://localhost");
    const call: Call = { method: init.method ?? "GET", url, headers: new Headers(init.headers), body: init.body };
    calls.push(call);
    return handler(call);
  });
  const client = createEnterpriseClient({ fetchImpl });
  const session = sessionState(role);
  render(
    <I18nProvider initialLang="en">
      <MemoryRouter initialEntries={[`/projects/${tenant}/${project}`]}>
        <Routes>
          <Route path="/projects/:tenant/:project" element={
            <ProductSessionContext.Provider value={{ client, session, scope: null }}>
              <ProjectDetailPage />
            </ProductSessionContext.Provider>
          } />
        </Routes>
      </MemoryRouter>
    </I18nProvider>,
  );
  return { calls, session };
}

/** 只读端点：Project、活动流、workspace overview 与设计首页。 */
function reads(call: Call): Response | null {
  if (call.method !== "GET") return null;
  if (call.url.pathname === projectPath) return json(projectView, 200, { ETag: '"project-etag"' });
  if (call.url.pathname === `${projectPath}/activities`) {
    expect(call.url.searchParams.get("limit")).toBe("50");
    return json(activities);
  }
  if (call.url.pathname === `${workspacePath}/overview`) return json(overview());
  if (call.url.pathname === `${workspacePath}/designs`) {
    return json({ items: [design], next_cursor: null, has_more: false, count: 1 });
  }
  return null;
}

it("shows real project counts, accessible workspaces, recent designs, attention and activity", async () => {
  const { calls } = mount((call) => reads(call) ?? unexpected(call));

  expect(await screen.findByRole("heading", { name: "Chip Project" })).toBeTruthy();
  // 同一段描述同时出现在页头与编辑框里，必须按元素类型区分，不能靠 getByText 撞唯一性。
  expect(screen.getByText("Tape-out candidate.", { selector: "p" })).toBeTruthy();
  // textarea 的受控值由 useEffect 在 loaded.data 到达后回填，须等待其 flush，避免全量并行下的抢跑。
  await waitFor(() =>
    expect((screen.getByLabelText("Description") as HTMLTextAreaElement).value).toBe("Tape-out candidate."),
  );
  expect(screen.getByText("7")).toBeTruthy();
  expect(screen.getByRole("link", { name: "main" }).getAttribute("href")).toBe("/workspaces/acme/chip/main");
  expect(screen.getByRole("link", { name: "FIFO" }).getAttribute("href"))
    .toBe(`/workspaces/acme/chip/main/designs/${designId}/overview`);
  expect(screen.getByRole("link", { name: "r".repeat(32) }).getAttribute("href")).toBe(`/workspaces/acme/chip/main/runs/${"r".repeat(32)}`);
  expect(screen.getByText(/edit_project/)).toBeTruthy();
  expect(screen.queryByText("not rendered")).toBeNull();

  const ideCalls = calls.filter((call) => call.url.pathname.startsWith("/api/v3/projects/")
    || call.url.pathname.endsWith("/designs"));
  expect(ideCalls.length).toBeGreaterThanOrEqual(3);
  for (const call of ideCalls) {
    expect(call.headers.get("Accept")).toBe(IDE_MEDIA_TYPE);
  }
});

it("saves project metadata with the ETag it just read", async () => {
  const { calls } = mount((call) => {
    if (call.method === "PATCH" && call.url.pathname === projectPath) {
      return json({ ...projectView, metadata: { description: "Frozen.", status: "archived" }, metadata_version: 4 }, 200, { ETag: '"project-etag-2"' });
    }
    return reads(call) ?? unexpected(call);
  });

  await screen.findByRole("heading", { name: "Chip Project" });
  fireEvent.change(screen.getByLabelText("Description"), { target: { value: "Frozen." } });
  fireEvent.change(screen.getByLabelText("Status"), { target: { value: "archived" } });
  fireEvent.click(screen.getByRole("button", { name: "Save project metadata" }));

  expect(await screen.findByText("Saved project metadata v4.")).toBeTruthy();
  const patch = calls.find((call) => call.method === "PATCH")!;
  expect(patch.headers.get("If-Match")).toBe('"project-etag"');
  expect(JSON.parse(String(patch.body))).toEqual({ schema: 1, description: "Frozen.", status: "archived" });
});

it("asks for a reload instead of retrying blindly when the project changed underneath", async () => {
  const { calls } = mount((call) => {
    if (call.method === "PATCH" && call.url.pathname === projectPath) {
      return json({ code: "PRECONDITION_FAILED", message: "stale project" }, 412);
    }
    return reads(call) ?? unexpected(call);
  });

  await screen.findByRole("heading", { name: "Chip Project" });
  fireEvent.click(screen.getByRole("button", { name: "Save project metadata" }));

  expect(await screen.findByText("This project changed since it was read. Reload and retry.")).toBeTruthy();
  expect(calls.filter((call) => call.method === "PATCH")).toHaveLength(1);
});

it("keeps every write disabled for a role without project administration", async () => {
  const { calls } = mount((call) => reads(call) ?? unexpected(call), "developer");

  expect(await screen.findByText("Your role can read this project but cannot change its metadata.")).toBeTruthy();
  expect((screen.getByRole("button", { name: "Save project metadata" }) as HTMLButtonElement).disabled).toBe(true);
  expect(calls.some((call) => call.method !== "GET")).toBe(false);
});

it("reports a workspace that failed to load instead of showing an empty rollup", async () => {
  mount((call) => {
    if (call.method === "GET" && call.url.pathname === `${workspacePath}/overview`) {
      return json({ code: "CAPABILITY_UNAVAILABLE", message: "overview is not enabled" }, 503);
    }
    return reads(call) ?? unexpected(call);
  });

  expect(await screen.findByText(/Could not load the workspace overview of main/)).toBeTruthy();
  await waitFor(() => expect(screen.getByText(/CAPABILITY_UNAVAILABLE \(503\)/)).toBeTruthy());
  // 设计列表仍然来自真实响应：单个 workspace 失败不能把其它数据一起清空。
  expect(screen.getByRole("link", { name: "FIFO" })).toBeTruthy();
});
