/**
 * 全屏画布页的冒烟测试：真实渲染 useBlockEditor + Canvas2D（jsdom 桩），
 * 验证模板装载、加块、撤销与检查器联动，不触碰任何运行证据。
 */
import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";

import { BlocksPage } from "./BlocksPage";

function renderPage() {
  return render(
    <MemoryRouter initialEntries={["/canvas?design=fifo"]}>
      <BlocksPage />
    </MemoryRouter>,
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
});
