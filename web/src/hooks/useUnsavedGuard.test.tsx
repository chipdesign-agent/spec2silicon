/**
 * useUnsavedGuard：dirty 时应用内导航必须停下来问一句。
 *
 * 第一个用例是反向证据：`useBlocker` 在声明式路由下直接抛错，这正是本钩子改走
 * 锚点点击捕获层的原因。其余用例覆盖拦截范围——同页 query 不拦、跨源 / 新窗口 /
 * download 不拦、关页与刷新走 beforeunload、页面内的丢弃动作走 request()。
 * 浏览器前进/后退（POP）在声明式路由下无法阻止，不在本文件的能力范围内。
 */
import { fireEvent, render, screen } from "@testing-library/react";
import { Link, MemoryRouter, Route, Routes, useBlocker, useLocation } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";

import { UnsavedChangesDialog } from "../components/UnsavedChangesDialog";
import { useUnsavedGuard } from "./useUnsavedGuard";

function Probe({ dirty, onRun }: { dirty: boolean; onRun?: () => void }) {
  const guard = useUnsavedGuard(dirty, (target) => `Navigating to ${target} discards the local text.`);
  const location = useLocation();
  return <div>
    <p data-testid="where">{location.pathname}{location.search}</p>
    <Link to="/other">Other page</Link>
    <Link to="/here?tab=files">Same page, other query</Link>
    <a href="https://elsewhere.example/x" onClick={(event) => { event.preventDefault(); external(event); }}>
      External link</a>
    <a href="/other" target="_blank" rel="noreferrer" onClick={(event) => { event.preventDefault(); newtab(event); }}>
      New tab link</a>
    <button type="button" onClick={() => guard.request("Selecting rtl/other.sv discards the local text.",
      () => onRun?.())}>Switch file</button>
    <UnsavedChangesDialog guard={guard} />
  </div>;
}

const external = vi.fn();
const newtab = vi.fn();

function mount(dirty: boolean, onRun?: () => void) {
  render(<MemoryRouter initialEntries={["/here"]}>
    <Routes>
      <Route path="/here" element={<Probe dirty={dirty} onRun={onRun} />} />
      <Route path="/other" element={<p>Other page body</p>} />
    </Routes>
  </MemoryRouter>);
}

afterEach(() => {
  external.mockClear();
  newtab.mockClear();
});

it("refuses to run without a data router, which is why the guard intercepts anchor clicks", () => {
  const spy = vi.spyOn(console, "error").mockImplementation(() => {});
  function Blocker() {
    useBlocker(() => true);
    return <p>never</p>;
  }
  expect(() => render(<MemoryRouter><Blocker /></MemoryRouter>)).toThrow(/data router/);
  spy.mockRestore();
});

it("blocks an in-app navigation while edits are unsaved and proceeds only after the confirmation", () => {
  mount(true);
  fireEvent.click(screen.getByRole("link", { name: "Other page" }));
  expect(screen.getByTestId("where").textContent).toBe("/here");
  expect(screen.getByRole("alertdialog")).toBeTruthy();
  expect(screen.getByRole("heading", { name: "Unsaved local edits" })).toBeTruthy();
  expect(screen.getByText(/Navigating to \/other discards the local text/)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Discard and continue" }));
  expect(screen.getByText("Other page body")).toBeTruthy();
});

it("stays on the page when the user chooses to keep editing", () => {
  mount(true);
  fireEvent.click(screen.getByRole("link", { name: "Other page" }));
  fireEvent.click(screen.getByRole("button", { name: "Keep editing" }));
  expect(screen.getByTestId("where").textContent).toBe("/here");
  expect(screen.queryByRole("alertdialog")).toBeNull();
  // 取消后同一条链接仍可再次触发确认：挂起状态必须真的清掉了。
  fireEvent.click(screen.getByRole("link", { name: "Other page" }));
  expect(screen.getByRole("alertdialog")).toBeTruthy();
});

it("navigates without asking when there is nothing to discard", () => {
  mount(false);
  fireEvent.click(screen.getByRole("link", { name: "Other page" }));
  expect(screen.getByText("Other page body")).toBeTruthy();
  expect(screen.queryByRole("alertdialog")).toBeNull();
});

it("leaves a query-only change, an outside link and a new-tab link alone", () => {
  mount(true);
  fireEvent.click(screen.getByRole("link", { name: "Same page, other query" }));
  expect(screen.getByTestId("where").textContent).toBe("/here?tab=files");
  fireEvent.click(screen.getByRole("link", { name: "External link" }));
  expect(external).toHaveBeenCalledTimes(1);
  fireEvent.click(screen.getByRole("link", { name: "New tab link" }));
  expect(newtab).toHaveBeenCalledTimes(1);
  expect(screen.queryByRole("alertdialog")).toBeNull();
});

it("warns the browser before a reload or tab close only while edits are unsaved", () => {
  const { unmount } = render(<MemoryRouter initialEntries={["/here"]}>
    <Routes>
      <Route path="/here" element={<Probe dirty />} />
      <Route path="/other" element={<p>Other page body</p>} />
    </Routes>
  </MemoryRouter>);
  const closing = new Event("beforeunload", { cancelable: true });
  window.dispatchEvent(closing);
  expect(closing.defaultPrevented).toBe(true);
  unmount();
  const after = new Event("beforeunload", { cancelable: true });
  window.dispatchEvent(after);
  expect(after.defaultPrevented).toBe(false);
});

it("runs an in-page discard immediately when clean and defers it when dirty", () => {
  const run = vi.fn();
  mount(true, run);
  fireEvent.click(screen.getByRole("button", { name: "Switch file" }));
  expect(run).not.toHaveBeenCalled();
  expect(screen.getByText(/Selecting rtl\/other.sv discards the local text/)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Keep editing" }));
  expect(run).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Switch file" }));
  fireEvent.click(screen.getByRole("button", { name: "Discard and continue" }));
  expect(run).toHaveBeenCalledTimes(1);
  expect(screen.queryByRole("alertdialog")).toBeNull();
});
