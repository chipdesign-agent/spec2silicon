/**
 * Design 一级页面外壳：导航必须指向真实路由，且只能有一个「当前页」。
 *
 * 这里的条目是链接而不是 tab：八个页面各自是一次路由切换，所以断言落在 href 上，
 * 而不是 aria-selected/面板挂载上。任何没有路由的条目都不允许出现在导航里。
 */
import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { expect, it, vi } from "vitest";

import { ApiError } from "../../api/shared";
import { I18nProvider } from "../../i18n/I18nContext";
import { RECENT_DESIGN_KEY } from "../../lib/workspaceLink";
import { DESIGN_PAGES, DesignShell, designPageHref, type DesignPageId } from "./DesignShell";

const root = "/workspaces/tenant/project/main";
const designId = "d".repeat(32);
const rev = "b".repeat(32);

/** 英文翻译下的期望标签（与 I18nContext 字典同步）。 */
const EXPECTED_LABELS: Record<string, string> = {
  "design.overview": "Overview",
  "design.blockDiagram": "Block Diagram",
  "design.files": "Files",
  "design.revisions": "Revisions",
  "design.tasks": "Tasks",
  "design.runs": "Runs",
  "design.reports": "Reports",
  "design.implementation": "Implementation",
};

function mountShell(current: DesignPageId, designError?: unknown) {
  render(<I18nProvider initialLang="en"><MemoryRouter initialEntries={[designPageHref(root, designId, current)]}>
    <DesignShell root={root} designId={designId} current={current} eyebrow="Design" title="Shared shell"
      description="One layout for all eight pages." designError={designError}
      context={<>head revision <code>{rev}</code></>}
      actions={<button type="button" onClick={vi.fn()}>Refresh shell</button>}>
      <p>Page body</p>
    </DesignShell>
  </MemoryRouter></I18nProvider>);
}

/** 记住的是当前空间、当前设计 —— 与真实侧栏写入的形状一致。 */
function rememberCurrentDesign() {
  window.localStorage.setItem(RECENT_DESIGN_KEY, JSON.stringify({
    scope: { tenant: "tenant", project: "project", workspace: "main" }, designId,
  }));
}

it("exposes the eight design pages as real routes, not as tabs over one url", () => {
  mountShell("files");
  const nav = screen.getByRole("navigation", { name: "Design sections" });
  const links = within(nav).getAllByRole("link");
  expect(links.map((link) => link.textContent)).toEqual(DESIGN_PAGES.map((page) => EXPECTED_LABELS[page.labelKey]));
  expect(links.map((link) => link.getAttribute("href")))
    .toEqual(DESIGN_PAGES.map((page) => designPageHref(root, designId, page.id)));
  expect(screen.queryByRole("tablist")).toBeNull();
});

it("marks exactly one current page and keeps the breadcrumb pointed at the design list", () => {
  mountShell("tasks");
  const nav = screen.getByRole("navigation", { name: "Design sections" });
  const current = within(nav).getAllByRole("link")
    .filter((link) => link.getAttribute("aria-current") === "page");
  expect(current.map((link) => link.textContent)).toEqual(["Tasks"]);
  expect(current[0]?.className).toContain("design-shell-tab-current");
  const trail = within(screen.getByRole("navigation", { name: "Design breadcrumb" }));
  expect(trail.getByRole("link", { name: "← Designs" }).getAttribute("href")).toBe(`${root}/designs`);
  expect(trail.getByText("Tasks").getAttribute("aria-current")).toBe("page");
});

it("encodes the design id so an awkward key cannot escape into another path", () => {
  const tricky = "a/b";
  render(<I18nProvider initialLang="en"><MemoryRouter initialEntries={[root]}>
    <DesignShell root={root} designId={tricky} current="canvas" eyebrow="Design" title="Canvas">
      <p>Body</p>
    </DesignShell>
  </MemoryRouter></I18nProvider>);
  const links = within(screen.getByRole("navigation", { name: "Design sections" })).getAllByRole("link");
  expect(links.map((link) => link.getAttribute("href")))
    .toEqual(DESIGN_PAGES.map((page) => `${root}/designs/a%2Fb/${page.id}`));
});

it("is reachable by keyboard in reading order without a bespoke key handler", () => {
  mountShell("runs");
  const nav = screen.getByRole("navigation", { name: "Design sections" });
  const links = within(nav).getAllByRole("link");
  links[0]?.focus();
  const visited: string[] = [];
  for (let step = 0; step < links.length; step += 1) {
    const active = document.activeElement as HTMLElement;
    visited.push(active.textContent ?? "");
    const next = active.nextElementSibling;
    // 原生 <a> 自己接管焦点，不需要 keyDown 处理；这里只确认顺序就是 DOM 顺序。
    if (next instanceof HTMLElement) next.focus();
  }
  expect(visited).toEqual(DESIGN_PAGES.map((page) => EXPECTED_LABELS[page.labelKey]));
});

it("renders the shared header once and leaves the page body to the caller", () => {
  mountShell("overview");
  expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
  expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Shared shell");
  expect(screen.getByText("One layout for all eight pages.")).toBeTruthy();
  expect(screen.getByText(/head revision/)).toBeTruthy();
  expect(screen.getByText(rev)).toBeTruthy();
  expect(screen.getByRole("button", { name: "Refresh shell" })).toBeTruthy();
  expect(screen.getByText("Page body")).toBeTruthy();
});

/**
 * 设计 404 时八条分区链接全是死链，留着等于把用户一次次送回同一个错误；
 * 「最近打开的设计」也必须作废，否则侧栏/抽屉还会继续引用它。
 */
it("hides the section links and drops the memory when the design is gone", () => {
  rememberCurrentDesign();
  mountShell("tasks", new ApiError(404, "RESOURCE_NOT_FOUND", "no such design", null));

  expect(screen.queryByRole("navigation", { name: "Design sections" })).toBeNull();
  expect(screen.getByRole("alert").textContent)
    .toContain("This design id is not available in the current workspace");
  expect(window.localStorage.getItem(RECENT_DESIGN_KEY)).toBeNull();
  // 回落入口必须还在：用户得能回到设计列表自己重选。
  expect(screen.getByRole("link", { name: "← Designs" }).getAttribute("href")).toBe(`${root}/designs`);
});

/** 503/网络故障不代表设计没了，不能借机抹掉用户记忆。 */
it("keeps the section links and the memory for a transient failure", () => {
  rememberCurrentDesign();
  mountShell("tasks", new ApiError(503, "NOT_INSTALLED", "tool unavailable", null));

  expect(screen.getByRole("navigation", { name: "Design sections" })).toBeTruthy();
  expect(window.localStorage.getItem(RECENT_DESIGN_KEY)).not.toBeNull();
});

/** 记忆指向别的设计时不得误删：并发页面刚打开的新设计不是本次 404 的过错方。 */
it("leaves a memory for a different design untouched", () => {
  window.localStorage.setItem(RECENT_DESIGN_KEY, JSON.stringify({
    scope: { tenant: "tenant", project: "project", workspace: "main" }, designId: "e".repeat(32),
  }));
  mountShell("tasks", new ApiError(404, "RESOURCE_NOT_FOUND", "no such design", null));

  expect(JSON.parse(window.localStorage.getItem(RECENT_DESIGN_KEY) ?? "{}").designId).toBe("e".repeat(32));
});
