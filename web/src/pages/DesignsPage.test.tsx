/** DesignsPage：只走 IDE v1 契约的签名游标列表与三个真实创建入口。 */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useParams } from "react-router-dom";
import { expect, it, vi } from "vitest";

import { createEnterpriseClient } from "../api/enterprise";
import { IDE_MEDIA_TYPE, type IdeDesignView, type IdeTemplateView } from "../api/ideDesigns";
import { DesignsPage } from "./DesignsPage";

const scope = { tenant: "tenant", project: "project", workspace: "main" };
const api = `/api/v3/workspaces/${scope.tenant}/${scope.project}/${scope.workspace}`;
const root = "/workspaces/tenant/project/main";
const designsPath = `${api}/designs`;
const templatesPath = `${api}/design-templates`;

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

function designView(key: string, overrides: Partial<IdeDesignView> = {}): IdeDesignView {
  return {
    schema: 1,
    design_id: key.padEnd(32, "0"),
    design_key: key,
    display_name: key.toUpperCase(),
    top_module: `${key}_top`,
    status: "active",
    metadata: { description: "", category: "", tags: [], template_source: null },
    metadata_version: 1,
    draft_authority: "assets",
    head_revision_id: null,
    head_seq: 0,
    created_by: "user:fixture",
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-02T00:00:00Z",
    ...overrides,
  };
}

const first = designView("alpha", { design_id: "1".repeat(32), head_seq: 2, head_revision_id: "a".repeat(32) });
const second = designView("beta", { design_id: "2".repeat(32) });
const third = designView("gamma", { design_id: "3".repeat(32) });
const created = designView("from-template", { design_id: "9".repeat(32), top_module: "fifo_top" });

const template: IdeTemplateView = {
  schema: 1,
  template: "fifo",
  display_name: "FIFO",
  summary: "Synchronous FIFO with registered read data.",
  difficulty: "basic",
  level: "L1",
  top_module: "fifo_top",
  ports: [{ name: "clk", direction: "input", width: 1 }, { name: "dout", direction: "output", width: 8 }],
  parameters: [{ name: "DEPTH", value: 16 }],
  clocks: [{ domain: "main", clock: "clk", reset: "rst", reset_active: 1, reset_timing: "synchronous" }],
  source_files: ["rtl/fifo_top.sv"],
  spec_checksum: `sha256:${"a".repeat(64)}`,
  verification_package: "fifo_basic",
};

function catalog(): Response {
  return json({ schema: 1, items: [template] });
}

function OverviewStub() {
  const { designId = "" } = useParams();
  return <p>Overview of {designId}</p>;
}

function mount(handler: (call: Call) => Response, canManage = true) {
  const calls: Call[] = [];
  const fetchImpl = vi.fn<typeof fetch>(async (input, init = {}) => {
    const url = new URL(String(input), "http://localhost");
    const call: Call = { method: init.method ?? "GET", url, headers: new Headers(init.headers), body: init.body };
    calls.push(call);
    return handler(call);
  });
  const client = createEnterpriseClient({ fetchImpl });
  const ide = client.ide(scope);
  render(
    <MemoryRouter initialEntries={[`${root}/designs`]}>
      <Routes>
        <Route path={`${root}/designs`} element={<DesignsPage ide={ide} root={root} canManage={canManage} />} />
        <Route path={`${root}/designs/:designId/overview`} element={<OverviewStub />} />
      </Routes>
    </MemoryRouter>,
  );
  return { calls };
}

function listCalls(calls: Call[]): Call[] {
  return calls.filter((call) => call.method === "GET" && call.url.pathname === designsPath);
}

it("pages through the signed cursor and stops when the server has no more", async () => {
  const { calls } = mount((call) => {
    if (call.url.pathname === templatesPath) return catalog();
    if (call.method === "GET" && call.url.pathname === designsPath) {
      if (call.url.searchParams.get("cursor") === "cursor-2") {
        return json({ items: [third], next_cursor: null, has_more: false, count: 3 });
      }
      return json({ items: [first, second], next_cursor: "cursor-2", has_more: true, count: 3 });
    }
    return unexpected(call);
  });

  expect(await screen.findByText("2 of 3 design(s) loaded.")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Load more designs" }));
  expect(await screen.findByText("3 of 3 design(s) loaded.")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Load more designs" })).toBeNull();

  const lists = listCalls(calls);
  expect(lists.map((call) => call.url.searchParams.get("cursor"))).toEqual([null, "cursor-2"]);
  expect(lists[0]!.url.searchParams.get("status")).toBe("active");
  expect(lists[0]!.url.searchParams.get("sort")).toBe("created_at:desc");
  expect(lists[0]!.url.searchParams.get("limit")).toBe("20");
  expect(lists[0]!.url.searchParams.has("q")).toBe(false);
  for (const call of calls) {
    expect(call.headers.get("Accept")).toBe(IDE_MEDIA_TYPE);
  }
});

it("starts a new signed query and drops the previous cursor when a filter changes", async () => {
  const { calls } = mount((call) => {
    if (call.url.pathname === templatesPath) return catalog();
    if (call.method === "GET" && call.url.pathname === designsPath) {
      const filtered = call.url.searchParams.has("q");
      return json({ items: [first], next_cursor: filtered ? null : "cursor-2", has_more: !filtered, count: 1 });
    }
    return unexpected(call);
  });

  expect(await screen.findByText("1 of 1 design(s) loaded.")).toBeTruthy();
  expect(screen.getByRole("button", { name: "Load more designs" })).toBeTruthy();

  fireEvent.change(screen.getByLabelText("Search"), { target: { value: "uart" } });
  fireEvent.click(screen.getByRole("button", { name: "Apply filters" }));

  await waitFor(() => expect(screen.queryByRole("button", { name: "Load more designs" })).toBeNull());
  const lists = listCalls(calls);
  expect(lists).toHaveLength(2);
  const latest = lists[lists.length - 1]!;
  expect(latest.url.searchParams.get("q")).toBe("uart");
  expect(latest.url.searchParams.has("cursor")).toBe(false);
});

it("creates a design from an approved template and lands on its overview", async () => {
  const { calls } = mount((call) => {
    if (call.url.pathname === templatesPath) return catalog();
    if (call.method === "GET" && call.url.pathname === designsPath) {
      return json({ items: [], next_cursor: null, has_more: false, count: 0 });
    }
    if (call.method === "POST" && call.url.pathname === designsPath) {
      return json(created, 201, { ETag: '"design-etag"' });
    }
    return unexpected(call);
  });

  const submit = await screen.findByRole("button", { name: "Create design from template" });
  const panel = within(screen.getByRole("region", { name: "New design from an approved template" }));
  fireEvent.change(panel.getByLabelText("Template"), { target: { value: "fifo" } });
  expect(panel.getByText(template.summary)).toBeTruthy();
  expect(panel.getByText("rtl/fifo_top.sv")).toBeTruthy();
  fireEvent.change(panel.getByLabelText("Design key"), { target: { value: "from-template" } });
  fireEvent.click(submit);

  expect(await screen.findByText(`Overview of ${created.design_id}`)).toBeTruthy();
  const post = calls.find((call) => call.method === "POST")!;
  expect(post.headers.get("Idempotency-Key")).toBeTruthy();
  expect(JSON.parse(String(post.body))).toEqual({
    schema: 1,
    design_key: "from-template",
    display_name: "",
    mode: "template",
    template: "fifo",
    description: "",
  });
});

it("creates a blank design with its own top module and no template", async () => {
  const { calls } = mount((call) => {
    if (call.url.pathname === templatesPath) return catalog();
    if (call.method === "GET" && call.url.pathname === designsPath) {
      return json({ items: [], next_cursor: null, has_more: false, count: 0 });
    }
    if (call.method === "POST" && call.url.pathname === designsPath) return json(created, 201);
    return unexpected(call);
  });

  const panel = within(await screen.findByRole("region", { name: "New blank design" }));
  fireEvent.change(panel.getByLabelText("Design key"), { target: { value: "uart" } });
  fireEvent.change(panel.getByLabelText("Top module"), { target: { value: "uart_top" } });
  fireEvent.change(panel.getByLabelText("Tags (comma separated)"), { target: { value: " uart , ,rtl " } });
  fireEvent.click(panel.getByRole("button", { name: "Create blank design" }));

  expect(await screen.findByText(`Overview of ${created.design_id}`)).toBeTruthy();
  const post = calls.find((call) => call.method === "POST")!;
  expect(JSON.parse(String(post.body))).toEqual({
    schema: 1,
    design_key: "uart",
    display_name: "",
    mode: "empty",
    top_module: "uart_top",
    description: "",
    category: "",
    tags: ["uart", "rtl"],
  });
});

it("refuses to page unsigned when the server has no cursor signing key", async () => {
  mount((call) => {
    if (call.url.pathname === templatesPath) return catalog();
    return json({ code: "CONFIGURATION_ERROR", message: "cursor signing key is not configured" }, 500);
  });

  expect(await screen.findByText(/CDA_IDE_CURSOR_KEY/)).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Load more designs" })).toBeNull();
});

it("keeps every creation entry disabled for a read-only role", async () => {
  const { calls } = mount((call) => {
    if (call.url.pathname === templatesPath) return catalog();
    if (call.method === "GET" && call.url.pathname === designsPath) {
      return json({ items: [], next_cursor: null, has_more: false, count: 0 });
    }
    return unexpected(call);
  }, false);

  expect(await screen.findByText("Your role can read designs but cannot create them.")).toBeTruthy();
  expect((await screen.findByRole("button", { name: "Create design from template" }) as HTMLButtonElement).disabled).toBe(true);
  expect((screen.getByRole("button", { name: "Create blank design" }) as HTMLButtonElement).disabled).toBe(true);
  expect((screen.getByRole("button", { name: "Create empty design for import" }) as HTMLButtonElement).disabled).toBe(true);
  expect(calls.some((call) => call.method !== "GET")).toBe(false);
});
