/**
 * R5 实况取证（Phase 1.2 / Stage E：**只记录，不重构**）。
 *
 * 为什么需要这条测试：裁决把"三个独立 session.spaces 实例"列为本轮不处理的风险，
 * 但"不处理"不等于"不取证"。审计时它是靠读代码推断出来的，本文件把它变成可执行事实。
 *
 * 事实链（源码位置，非推测）：
 * - `App.tsx:84` 用 `<ProductShell>` 包住 `path="*"`，即布局壳只在首次进入产品区时挂载一次；
 * - `ProductShell.tsx:22` 自己调一次 `useEnterpriseSession`，经 `ProductSessionContext` 供
 *   `WorkspaceSwitcher.tsx` 的 `session.spaces` 使用（顶栏第二行的空间选择器）；
 * - `EnterprisePage.tsx:29`（挂在 `/settings/access` 下）**另起一个实例**，
 *   `SpaceGovernance` 的 `onChanged={session.refresh}` 只刷新这一个；
 * - `useEnterpriseSession.ts:20` → `useAbortableLoad(loader, [client])`：依赖只有 `client`，
 *   加载时机为"挂载"与"显式 refresh"，没有轮询、没有跨实例失效通知。
 *
 * 结论：同一棵树里的两个调用方各持一份互不相干的会话载荷。治理页改完可见性会立刻收敛，
 * 但顶部切换器的那份副本要等到整页重载才会更新——点它就是本轮修掉的那类 404 体验，
 * 只是成因在客户端缓存。修复需要引入全局状态管理，裁决明确禁止，故此处只锁定行为。
 */
import { act, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { createEnterpriseClient, type EnterpriseClient, type SpaceViewV3 } from "../api/enterprise";
import { useEnterpriseSession, type EnterpriseSessionState } from "./useEnterpriseSession";

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

/** 每次响应换一个工作区名，这样"谁刷新了"能从渲染结果里直接看出来。 */
function makeClient(): { client: EnterpriseClient; calls: () => number } {
  let seen = 0;
  const fetchImpl = vi.fn<typeof fetch>(async () => {
    seen += 1;
    const space: SpaceViewV3 = {
      tenant: "local", tenant_name: "Local",
      project: "p", project_name: "P",
      workspace: `ws-${seen}`, workspace_name: `Space ${seen}`,
      owner: "user:r5", visibility: "shared", role: "developer",
    };
    return json({
      subject: "user:r5", kind: "user", issuer: "local", via: "cookie",
      expires_at: null, csrf_token: "fixture-csrf", roles: [], spaces: [space],
    });
  });
  return { client: createEnterpriseClient({ fetchImpl }), calls: () => seen };
}

type Slot = "shell" | "page";

function Probe({ slot, client, sink }: { slot: Slot; client: EnterpriseClient; sink: Record<Slot, EnterpriseSessionState | null> }) {
  const session = useEnterpriseSession(client);
  // 渲染期写入：不触发额外渲染，只把 refresh 句柄留给断言用。
  sink[slot] = session;
  return <p data-testid={slot}>{session.spaces.map((item) => item.workspace).join(",")}</p>;
}

describe("useEnterpriseSession 实例之间不共享载荷（R5）", () => {
  let sink: Record<Slot, EnterpriseSessionState | null>;

  beforeEach(() => {
    sink = { shell: null, page: null };
  });

  it("每个调用方各自发一次会话请求", async () => {
    const { client, calls } = makeClient();
    render(
      <>
        <Probe slot="shell" client={client} sink={sink} />
        <Probe slot="page" client={client} sink={sink} />
      </>,
    );
    await waitFor(() => expect(screen.getByTestId("shell").textContent).toBe("ws-1"));
    await waitFor(() => expect(screen.getByTestId("page").textContent).toBe("ws-2"));
    // 两个实例、两次请求：会话载荷没有被复用，也没有被缓存共享。
    expect(calls()).toBe(2);
  });

  it("其中一个 refresh 不会让另一个收敛", async () => {
    const { client, calls } = makeClient();
    render(
      <>
        <Probe slot="shell" client={client} sink={sink} />
        <Probe slot="page" client={client} sink={sink} />
      </>,
    );
    await waitFor(() => expect(sink.page?.spaces.length).toBe(1));
    const before = calls();
    const staleBefore = screen.getByTestId("shell").textContent;

    // 这正是 EnterprisePage 把 onChanged 接到自己的 session.refresh 上时发生的事。
    act(() => {
      sink.page?.refresh();
    });
    await waitFor(() => expect(screen.getByTestId("page").textContent).toBe("ws-3"));

    expect(calls()).toBe(before + 1);
    // 关键取证：只多了一次请求，另一份副本依旧停在旧清单上。
    expect(screen.getByTestId("shell").textContent).toBe(staleBefore);
    expect(screen.getByTestId("shell").textContent).not.toBe("ws-3");
  });

  it("没有任何自动轮询会把过期副本捞回来", async () => {
    vi.useFakeTimers();
    try {
      const { client, calls } = makeClient();
      render(<Probe slot="shell" client={client} sink={sink} />);
      await act(async () => {
        await Promise.resolve();
      });
      expect(calls()).toBe(1);
      // 真实场景里这段时间足够用户在别处改完可见性再点顶部切换器。
      await act(async () => {
        vi.advanceTimersByTime(120_000);
      });
      expect(calls()).toBe(1);
    } finally {
      vi.useRealTimers();
    }
  });
});
