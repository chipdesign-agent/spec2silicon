/**
 * 侧边导航：企业入口只由 enterpriseAvailable 决定显隐。
 * 不可用时整组隐藏（不是禁用），避免出现点了才知道服务不存在的入口。
 */
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";

import { SidebarNav } from "./SidebarNav";

function renderNav(enterpriseAvailable: boolean) {
  return render(
    <MemoryRouter>
      <SidebarNav health={null} enterpriseAvailable={enterpriseAvailable} />
    </MemoryRouter>,
  );
}

describe("SidebarNav", () => {
  it("shows the enterprise console entry when the service is available", () => {
    renderNav(true);

    expect(screen.getByText("Enterprise")).toBeTruthy();
    expect(screen.getByRole("link", { name: /Console/ })).toBeTruthy();
  });

  it("hides the enterprise group when the service is unavailable", () => {
    renderNav(false);

    expect(screen.queryByText("Enterprise")).toBeNull();
    expect(screen.queryByRole("link", { name: /Console/ })).toBeNull();
    // 控制台自身的导航不受影响。
    expect(screen.getByRole("link", { name: /Runs/ })).toBeTruthy();
    expect(screen.getByRole("link", { name: /Designs/ })).toBeTruthy();
  });
});
