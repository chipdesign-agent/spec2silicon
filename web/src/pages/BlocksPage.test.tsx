/**
 * 全屏画布页的冒烟测试：真实渲染 useBlockEditor + Canvas2D（jsdom 桩），
 * 验证模板装载、加块、撤销、检查器联动与右侧 AI 评审面板，不触碰任何运行证据。
 *
 * 使用 ApiProvider 的原因：AI 评审面板走 useApi()，没有 provider 会直接抛错；
 * 这里不发起真实请求（面板只在用户点 Ask AI 时才调用 client）。
 */
import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it } from "vitest";

import { ApiProvider } from "../api/provider";
import { BlocksPage } from "./BlocksPage";

function renderPage() {
  return render(
    <ApiProvider>
      <MemoryRouter initialEntries={["/canvas?design=fifo"]}>
        <BlocksPage />
      </MemoryRouter>
    </ApiProvider>,
  );
}

/** 带路由表：用于验证 Esc / 返回链接确实把用户带回控制台。 */
function renderRouted() {
  return render(
    <ApiProvider>
      <MemoryRouter initialEntries={["/canvas?design=fifo"]}>
        <Routes>
          <Route path="/canvas" element={<BlocksPage />} />
          <Route path="/" element={<p>console home</p>} />
        </Routes>
      </MemoryRouter>
    </ApiProvider>,
  );
}

describe("BlocksPage", () => {
  it("renders the full-screen editor with the FIFO template", async () => {
    renderPage();
    expect(screen.getByTestId("blocks-canvas")).toBeTruthy();
    const tree = await screen.findByRole("complementary", { name: "Semantic tree" });
    expect(within(tree).getByText("storage_array")).toBeTruthy();
    expect(within(tree).getByText("write_ptr")).toBeTruthy();
    expect(screen.getByText(/17 blocks/)).toBeTruthy();
    expect(screen.getByText(/28 nets/)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Auto layout" })).toBeTruthy();
  });

  it("adds a block and undoes it back to the template count", async () => {
    renderPage();
    await screen.findByText(/17 blocks/);
    fireEvent.click(screen.getByRole("button", { name: "Add block" }));
    expect(screen.getByText(/18 blocks/)).toBeTruthy();
    const tree = screen.getByRole("complementary", { name: "Semantic tree" });
    expect(within(tree).getByText("register")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    expect(screen.getByText(/17 blocks/)).toBeTruthy();
    expect(within(tree).queryByText("register")).toBeNull();
  });

  it("selects a block from the semantic tree and shows it in the inspector", async () => {
    renderPage();
    const tree = await screen.findByRole("complementary", { name: "Semantic tree" });
    fireEvent.click(within(tree).getByText("storage_array"));
    const name = screen.getByLabelText("Name") as HTMLInputElement;
    expect(name.value).toBe("storage_array");
    expect(screen.getByText("Ports (7)")).toBeTruthy();
  });

  it("keeps the AI review panel visible and focuses the prompt from the toolbar", async () => {
    renderPage();
    const tree = await screen.findByRole("complementary", { name: "Semantic tree" });

    // 未选中块：入口说明 + 禁用输入框，面板本身必须在右侧栏里（丢失即失败）。
    const ai = screen.getByLabelText("AI advice");
    expect(within(ai).getByText(/Select a block to ask the AI/)).toBeTruthy();
    const question = within(ai).getByLabelText("Question") as HTMLTextAreaElement;
    expect(question.disabled).toBe(true);

    // 选中块后：上下文说明 + 可用输入框 + 快捷问题。
    fireEvent.click(within(tree).getByText("storage_array"));
    expect(within(ai).getByText(/Context sent/)).toBeTruthy();
    expect(within(ai).getByRole("button", { name: "Review widths" })).toBeTruthy();
    expect(within(ai).getByRole("button", { name: "Check reset handling" })).toBeTruthy();
    expect(question.disabled).toBe(false);

    // 工具条 "Ask AI" 把焦点送到提问框。
    fireEvent.click(screen.getByRole("button", { name: "Ask AI about the selected block" }));
    expect(document.activeElement).toBe(question);
  });

  it("offers a back-to-console link in the immersive toolbar", () => {
    renderRouted();
    const link = screen.getByRole("link", { name: "Back to console" });
    expect(link.getAttribute("href")).toBe("/");
    fireEvent.click(link);
    expect(screen.getByText("console home")).toBeTruthy();
  });

  it("collapses the semantic tree into an icon rail that still selects blocks", async () => {
    renderPage();
    const tree = await screen.findByRole("complementary", { name: "Semantic tree" });

    fireEvent.click(within(tree).getByRole("button", { name: "Collapse semantic tree" }));
    expect(within(tree).queryByText("storage_array")).toBeNull();

    // 图标栏只显示 kind；点击仍能选中块并联动检查器。
    fireEvent.click(within(tree).getByRole("button", { name: "storage_array" }));
    expect((screen.getByLabelText("Name") as HTMLInputElement).value).toBe("storage_array");

    fireEvent.click(within(tree).getByRole("button", { name: "Expand semantic tree" }));
    expect(within(tree).getByText("storage_array")).toBeTruthy();
  });

  it("opens the command palette with Ctrl+K and runs a toolbar-equivalent command", async () => {
    renderPage();
    await screen.findByText(/17 blocks/);
    expect((screen.getByLabelText("Grid") as HTMLInputElement).checked).toBe(true);

    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    const dialog = await screen.findByRole("dialog", { name: "Command palette" });
    const search = within(dialog).getByLabelText("Search commands");
    expect(document.activeElement).toBe(search);

    fireEvent.change(search, { target: { value: "grid" } });
    fireEvent.click(within(dialog).getByRole("option", { name: /Hide grid/ }));

    expect(screen.queryByRole("dialog", { name: "Command palette" })).toBeNull();
    expect((screen.getByLabelText("Grid") as HTMLInputElement).checked).toBe(false);
  });

  it("clears the selection on Esc and only then leaves the canvas", async () => {
    renderRouted();
    const tree = await screen.findByRole("complementary", { name: "Semantic tree" });
    fireEvent.click(within(tree).getByText("storage_array"));
    expect(screen.getByLabelText("Name")).toBeTruthy();

    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.queryByLabelText("Name")).toBeNull();
    expect(screen.queryByText("console home")).toBeNull();

    fireEvent.keyDown(window, { key: "Escape" });
    expect(await screen.findByText("console home")).toBeTruthy();
  });
});
