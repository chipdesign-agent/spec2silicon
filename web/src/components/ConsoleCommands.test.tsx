import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ConsoleCommands, ThemeControl, readThemePreference } from "./ConsoleCommands";
import { registerSystemVerilog, SV_THEME_DARK } from "../lib/svLanguage";
import type * as Monaco from "monaco-editor";

function Location() { return <output>{useLocation().pathname}</output>; }
function setup() { render(<MemoryRouter><ConsoleCommands /><Location /></MemoryRouter>); }

beforeEach(() => { localStorage.removeItem("cda.theme"); document.documentElement.removeAttribute("data-theme"); });
afterEach(() => { cleanup(); vi.restoreAllMocks(); document.documentElement.removeAttribute("style"); });

describe("控制台共用主题与命令", () => {
  it("显式主题可持久保存，跟随系统移除根节点覆盖，多个控件同步", () => {
    render(<><ThemeControl /><ThemeControl /></>);
    const selects = screen.getAllByLabelText("Theme") as HTMLSelectElement[];
    fireEvent.change(selects[0]!, { target: { value: "dark" } });
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(selects[1]!.value).toBe("dark");
    expect(readThemePreference()).toBe("dark");
    fireEvent.change(selects[1]!, { target: { value: "system" } });
    expect(document.documentElement.hasAttribute("data-theme")).toBe(false);
    expect(selects[0]!.value).toBe("system");
  });

  it("持久存储不可用不影响当前主题，并如实提示", () => {
    render(<ThemeControl />);
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("denied"); });
    fireEvent.change(screen.getByLabelText("Theme"), { target: { value: "light" } });
    expect(document.documentElement.dataset.theme).toBe("light");
    expect(screen.getByRole("status").textContent).toContain("could not be saved");
  });

  it("Ctrl+K 复用画布面板，搜索导航，Escape 只关闭", () => {
    setup();
    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    const search = screen.getByLabelText("Search commands");
    fireEvent.change(search, { target: { value: "design catalog" } });
    fireEvent.keyDown(search, { key: "Enter" });
    expect(screen.getByRole("status").textContent).toBe("/designs");
    expect(screen.queryByRole("dialog")).toBeNull();
    fireEvent.keyDown(window, { key: "k", metaKey: true });
    fireEvent.keyDown(screen.getByLabelText("Search commands"), { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByRole("status").textContent).toBe("/designs");
  });

  it("主题命令使用与选择器相同的根节点机制", () => {
    setup();
    fireEvent.click(screen.getByRole("button", { name: /Commands/ }));
    fireEvent.change(screen.getByLabelText("Search commands"), { target: { value: "theme dark" } });
    fireEvent.keyDown(screen.getByLabelText("Search commands"), { key: "Enter" });
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect((screen.getByLabelText("Theme") as HTMLSelectElement).value).toBe("dark");
  });

  it("Monaco 主题读取令牌，缺失颜色不伪造；重新注册可随主题更新", () => {
    const defineTheme = vi.fn();
    const monaco = { languages: { getLanguages: () => [{ id: "systemverilog" }] }, editor: { defineTheme } } as unknown as typeof Monaco;
    registerSystemVerilog(monaco);
    expect(defineTheme.mock.calls[0]![1].colors).toEqual({});
    document.documentElement.style.setProperty("--text", "#123456");
    registerSystemVerilog(monaco);
    expect(defineTheme).toHaveBeenLastCalledWith(expect.any(String), expect.objectContaining({
      colors: expect.objectContaining({ "editor.foreground": "#123456" }),
    }));
    expect(defineTheme.mock.calls[2]![0]).toBe(SV_THEME_DARK);
  });
});
