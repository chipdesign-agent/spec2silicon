/**
 * 持久活动通知面板：所有断言都围绕「数字来自服务端，不是前端拼出来的」。
 *
 * 1. 种类下拉的数据源是服务端回显的 `available_kinds`，本地清单不参与；
 * 2. `total` 是过滤命中的总量，`complete=false` 必须说明这一页被截断；
 * 3. 过滤与续页都走服务端参数，条件一变已加载的旧页立即作废；
 * 4. 保留期外没有归档，面板必须这么说。
 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { createEnterpriseClient, type SpaceRefV3 } from "../../api/enterprise";
import { I18nProvider } from "../../i18n/I18nContext";
import { NotificationFeed } from "./NotificationFeed";

const scope: SpaceRefV3 = { tenant: "acme", project: "chip", workspace: "main" };
const root = "/workspaces/acme/chip/main";
const apiRoot = `/api/v3/workspaces/${scope.tenant}/${scope.project}/${scope.workspace}`;
const feedUrl = `${apiRoot}/notifications`;
const runId = "c".repeat(32);

/** 服务端通知级种类；额外塞一个只有响应里才有的种类，用来证明下拉框不是本地抄的。 */
const AVAILABLE = ["debug_updated", "patch_decided", "patch_proposed", "patch_updated", "recovery_attempt",
  "run_child_created", "run_manifest_published", "repair_canceled", "session_revoked"];

function entry(eventId: number, overrides: Record<string, unknown> = {}) {
  return {
    event_id: eventId, run_id: runId, seq: eventId % 10 + 1, kind: "patch_proposed", job_id: null,
    created_at: "2026-12-01T10:00:00Z", payload: { proposal_id: "p".repeat(32) }, ...overrides,
  };
}

function page(items: unknown[], overrides: Record<string, unknown> = {}) {
  return {
    items, next_cursor: null, has_more: false, count: items.length, total: items.length,
    filters: { kinds: [], run_id: null, limit: 50 }, available_kinds: AVAILABLE,
    retention_days: 7, complete: true, ...overrides,
  };
}

type Handler = (url: string, init: RequestInit) => Response;

function mount(handler: Handler, run?: string) {
  const fetchImpl = vi.fn<typeof fetch>(async (input, init = {}) => handler(String(input), init));
  render(<I18nProvider initialLang="en"><MemoryRouter initialEntries={[root]}>
    <NotificationFeed api={createEnterpriseClient({ fetchImpl }).workspace(scope)} root={root} runId={run} />
  </MemoryRouter></I18nProvider>);
  return fetchImpl;
}

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

/** 下标记录在 `noUncheckedIndexedAccess` 下是「可能没有」：请求没发出去就是测试写错了。 */
function urlOf(call: Parameters<typeof fetch> | undefined): string {
  if (!call) throw new Error("no request was recorded");
  return String(call[0]);
}

beforeEach(() => { vi.restoreAllMocks(); });

describe("NotificationFeed", () => {
  it("lists persisted events and takes the kind options from the service", async () => {
    mount(() => json(page([entry(1002), entry(1001, { kind: "debug_updated" })])));

    await waitFor(() => expect(screen.getByText("2 of 2 recorded events")).toBeTruthy());
    // 种类同时出现在下拉框 option 里，断言得锁在行内徽标上。
    expect(screen.getByText("patch_proposed", { selector: ".state-badge" })).toBeTruthy();
    expect(screen.getByText("debug_updated", { selector: ".state-badge" })).toBeTruthy();
    // 下拉框直接来自响应里的 available_kinds：这个种类没有任何本地清单认识它。
    expect(await screen.findByRole("option", { name: "session_revoked" })).toBeTruthy();
    // 每一行都链到它自己的 Run。
    expect(screen.getAllByRole("link", { name: runId })).toHaveLength(2);
  });

  it("sends the chosen kind to the service instead of filtering loaded rows", async () => {
    const fetchImpl = mount(() => json(page([entry(1002)])));
    await screen.findByText("1 of 1 recorded events");
    fetchImpl.mockClear();

    fireEvent.change(screen.getByLabelText("Event kind"), { target: { value: "debug_updated" } });

    await waitFor(() => expect(fetchImpl).toHaveBeenCalled());
    const url = urlOf(fetchImpl.mock.calls[0]);
    expect(url.startsWith(`${feedUrl}?`)).toBe(true);
    expect(new URL(url, "http://localhost").searchParams.getAll("kinds")).toEqual(["debug_updated"]);
  });

  it("scopes the feed to one run when a run id is given", async () => {
    const fetchImpl = mount(() => json(page([entry(1002)])), runId);
    await screen.findByText("1 of 1 recorded events");
    const url = urlOf(fetchImpl.mock.calls[0]);
    expect(new URL(url, "http://localhost").searchParams.get("run_id")).toBe(runId);
    expect(new URL(url, "http://localhost").searchParams.get("limit")).toBe("50");
  });

  it("reports the filtered total and says the page is truncated without a cursor", async () => {
    mount(() => json(page([entry(1002)], { total: 140, complete: false })));

    await waitFor(() => expect(screen.getByText("1 of 140 recorded events")).toBeTruthy());
    expect(screen.getByText(/could not issue a continuation cursor/)).toBeTruthy();
    expect(screen.queryByText("Load older events")).toBeNull();
  });

  it("appends older events with the server cursor and drops them when the filter changes", async () => {
    let calls = 0;
    const fetchImpl = mount((url) => {
      const cursor = new URL(url, "http://localhost").searchParams.get("cursor");
      if (cursor === "cursor-2") return json(page([entry(1001, { kind: "run_child_created" })], { total: 3, next_cursor: null, has_more: false }));
      calls += 1;
      return json(page([entry(1002)], { total: 3, next_cursor: "cursor-2", has_more: true }));
    });
    await screen.findByText("1 of 3 recorded events");
    expect(calls).toBe(1);

    fireEvent.click(screen.getByRole("button", { name: "Load older events" }));
    await waitFor(() => expect(screen.getByText("2 of 3 recorded events")).toBeTruthy());
    expect(screen.getByText("run_child_created", { selector: ".state-badge" })).toBeTruthy();
    expect(screen.queryByText("Load older events")).toBeNull();
    // 续页请求带着服务端给的游标，前端自己不去猜 offset。
    const url = urlOf(fetchImpl.mock.calls.at(-1));
    expect(new URL(url, "http://localhost").searchParams.get("cursor")).toBe("cursor-2");

    // 换过滤条件后旧游标的绑定就失效了，续页出来的行必须作废。
    fireEvent.change(screen.getByLabelText("Event kind"), { target: { value: "patch_updated" } });
    await waitFor(() => expect(screen.getByText("1 of 3 recorded events")).toBeTruthy());
    expect(screen.queryByText("run_child_created", { selector: ".state-badge" })).toBeNull();
  });

  it("keeps the loaded rows when a refresh fails instead of showing an empty feed", async () => {
    let loads = 0;
    mount(() => {
      loads += 1;
      return loads === 1 ? json(page([entry(1002)], { total: 4 })) : json({ code: "INTERNAL", message: "boom" }, 500);
    });
    await screen.findByText("1 of 4 recorded events");

    fireEvent.click(screen.getByRole("button", { name: "Refresh" }));

    await waitFor(() => expect(screen.getByText(/Persistent activity could not be loaded/)).toBeTruthy());
    expect(screen.getByText("Showing the last loaded page. Refresh failed.")).toBeTruthy();
    expect(screen.getByText("1 of 4 recorded events")).toBeTruthy();
  });

  it("states the retention window instead of claiming a full history", async () => {
    mount(() => json(page([], { total: 0 })));
    await waitFor(() => expect(screen.getByText("0 of 0 recorded events")).toBeTruthy());
    expect(screen.getByText("No events recorded in the retained window for these filters.")).toBeTruthy();
    expect(screen.getByText(/retained for 7 days/)).toBeTruthy();
  });
});
