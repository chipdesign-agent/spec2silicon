/**
 * ErrorBoundary 测试：渲染崩溃时显示错误页而非白屏。
 */
import { render, screen, fireEvent } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { ErrorBoundary } from "./ErrorBoundary";

function Boom(): never {
  throw new Error("Test crash");
}

function Ok() {
  return <div role="status">OK</div>;
}

describe("ErrorBoundary", () => {
  it("renders children when no error", () => {
    render(<ErrorBoundary><Ok /></ErrorBoundary>);
    expect(screen.getByRole("status")).toBeTruthy();
  });

  it("shows error UI when child throws", () => {
    // 抑制 React 的错误日志，保持测试输出干净。
    const spy = vi.spyOn(console, "error").mockImplementation(() => undefined);
    render(<ErrorBoundary><Boom /></ErrorBoundary>);
    spy.mockRestore();

    expect(screen.getByRole("alert")).toBeTruthy();
    expect(screen.getByText("Something went wrong")).toBeTruthy();
    expect(screen.getByText("Reload page")).toBeTruthy();
    expect(screen.getByText("Try again")).toBeTruthy();
  });

  it("calls onError callback when child throws", () => {
    const spy = vi.spyOn(console, "error").mockImplementation(() => undefined);
    const onError = vi.fn();
    render(<ErrorBoundary onError={onError}><Boom /></ErrorBoundary>);
    spy.mockRestore();

    expect(onError).toHaveBeenCalledTimes(1);
    expect(onError.mock.calls[0][0].message).toBe("Test crash");
  });

  it("reset restores children after try again", () => {
    const spy = vi.spyOn(console, "error").mockImplementation(() => undefined);
    let shouldCrash = true;
    function MaybeBoom() {
      if (shouldCrash) throw new Error("crash");
      return <div role="status">Recovered</div>;
    }

    const { rerender } = render(<ErrorBoundary><MaybeBoom /></ErrorBoundary>);
    expect(screen.getByText("Something went wrong")).toBeTruthy();

    // 修复后点 Try again
    shouldCrash = false;
    fireEvent.click(screen.getByText("Try again"));

    // 重新渲染后应显示恢复的内容
    rerender(<ErrorBoundary><MaybeBoom /></ErrorBoundary>);
    expect(screen.getByRole("status")).toBeTruthy();
    expect(screen.getByText("Recovered")).toBeTruthy();
    spy.mockRestore();
  });
});
