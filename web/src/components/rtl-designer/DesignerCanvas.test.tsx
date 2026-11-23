/**
 * 画布交互契约：点块选中、点空白清空、点端口进入连线状态。
 *
 * 这里只断言回调是否被正确触发；坐标换算与拖拽属于浏览器行为，
 * 由人工验收覆盖，不在 jsdom 里伪造布局。
 */
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { fifoStarterDesign } from "../../lib/rtlDesign";
import { DesignerCanvas } from "./DesignerCanvas";

function renderCanvas() {
  const graph = fifoStarterDesign();
  const onSelectModule = vi.fn();
  const onSelectNet = vi.fn();
  const onPortClick = vi.fn();
  const onMove = vi.fn();
  const { container } = render(
    <DesignerCanvas
      graph={graph}
      selectedId={null}
      selectedNetId={null}
      pending={null}
      onSelectModule={onSelectModule}
      onSelectNet={onSelectNet}
      onPortClick={onPortClick}
      onMove={onMove}
    />,
  );
  return { graph, container, onSelectModule, onSelectNet, onPortClick, onMove };
}

describe("DesignerCanvas", () => {
  it("selects the block whose body is clicked", () => {
    const { graph, container, onSelectModule, onSelectNet } = renderCanvas();
    const writePtr = graph.modules.find((module) => module.name === "write_ptr");
    expect(writePtr).toBeTruthy();

    const group = container.querySelector(`[data-module-id="${writePtr!.id}"]`);
    expect(group).toBeTruthy();
    fireEvent.click(group!);

    expect(onSelectModule).toHaveBeenCalledWith(writePtr!.id);
    expect(onSelectModule).not.toHaveBeenCalledWith(null);
    expect(onSelectNet).toHaveBeenCalledWith(null);
  });

  it("clears the selection when the empty canvas is clicked", () => {
    const { onSelectModule } = renderCanvas();
    fireEvent.click(screen.getByRole("img", { name: "RTL block diagram" }));
    expect(onSelectModule).toHaveBeenCalledWith(null);
  });

  it("routes a port click to the wiring state machine", () => {
    const { graph, container, onPortClick } = renderCanvas();
    const fullLogic = graph.modules.find((module) => module.name === "full_logic");
    expect(fullLogic).toBeTruthy();
    const output = fullLogic!.ports.find((port) => port.direction === "output");
    expect(output).toBeTruthy();

    const circle = container.querySelector(
      `[data-module-id="${fullLogic!.id}"] [data-port-id="${output!.id}"]`,
    );
    expect(circle).toBeTruthy();
    fireEvent.click(circle!);

    expect(onPortClick).toHaveBeenCalledWith({ module: fullLogic!.id, port: output!.id });
  });
});
