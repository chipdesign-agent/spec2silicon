import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { CommandPalette } from "./CommandPalette";

function build() {
  const fit = vi.fn<() => void>();
  const layout = vi.fn<() => void>();
  const close = vi.fn<() => void>();
  return {
    commands: [
      { id: "fit", label: "Fit to content", hint: "F", run: fit },
      { id: "layout", label: "Auto layout", keywords: "arrange", run: layout },
    ],
    fit,
    layout,
    close,
  };
}

describe("CommandPalette", () => {
  it("聚焦搜索框，过滤后回车执行当前命令并关闭", () => {
    const { commands, fit, layout, close } = build();
    render(<CommandPalette commands={commands} onClose={close} />);
    const input = screen.getByLabelText("Search commands");
    expect(document.activeElement).toBe(input);

    fireEvent.change(input, { target: { value: "arrange" } });
    expect(screen.getAllByRole("option")).toHaveLength(1);

    fireEvent.keyDown(input, { key: "Enter" });
    expect(layout).toHaveBeenCalledTimes(1);
    expect(fit).not.toHaveBeenCalled();
    expect(close).toHaveBeenCalledTimes(1);
  });

  it("方向键移动选择、点击条目执行、Esc 只关闭不执行", () => {
    const { commands, fit, layout, close } = build();
    render(<CommandPalette commands={commands} onClose={close} />);
    const input = screen.getByLabelText("Search commands");

    fireEvent.keyDown(input, { key: "ArrowDown" });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(layout).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole("option", { name: /Fit to content/ }));
    expect(fit).toHaveBeenCalledTimes(1);

    fireEvent.keyDown(input, { key: "Escape" });
    expect(close).toHaveBeenCalledTimes(3);
  });

  it("没有匹配项时给出空状态，回车不执行任何命令", () => {
    const { commands, fit, layout, close } = build();
    render(<CommandPalette commands={commands} onClose={close} />);
    const input = screen.getByLabelText("Search commands");
    fireEvent.change(input, { target: { value: "zzz" } });
    expect(screen.queryAllByRole("option")).toHaveLength(0);
    expect(screen.getByText("No matching command.")).toBeTruthy();
    fireEvent.keyDown(input, { key: "Enter" });
    expect(fit).not.toHaveBeenCalled();
    expect(layout).not.toHaveBeenCalled();
    expect(close).not.toHaveBeenCalled();
  });
});
