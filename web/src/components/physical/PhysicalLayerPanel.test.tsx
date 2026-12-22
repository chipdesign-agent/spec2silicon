/**
 * 层面板：行、计数、可见性动作都必须与传进来的 entries 完全一致。
 *
 * 这里钉住四条口径：
 * 1. 面板只列 entries（= 画面上真正画出来的层），不额外从 design.layers 补行；
 * 2. `loading` 与「解析出来但没有可绘制层」是两句话，不能共用一条空提示；
 * 3. 掩膜色是数据不是主题，原样上屏；`unmapped` 行必须标出「这是原始层号不是层名」；
 * 4. 从「默认」切到手工勾选时，先把当前生效集合展开，避免出现「只勾一个却出来好几层」。
 */
import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { I18nProvider } from "../../i18n/I18nContext";
import { LAYER_GAP, SHAPE_HEIGHT } from "../../lib/physical/physicalScene";
import type { PhysicalLayerEntry } from "../../lib/physical/physicalScene";
import { PhysicalLayerPanel } from "./PhysicalLayerPanel";

function entry(overrides: Partial<PhysicalLayerEntry> & { name: string }): PhysicalLayerEntry {
  const level = overrides.level ?? 3;
  return {
    role: "wire",
    color: "#d32f2f",
    level,
    gdsLayer: 10,
    gdsDatatype: 0,
    shapes: 5,
    vertices: 20,
    roles: { wire: 5 },
    bbox: null,
    visible: true,
    zMin: level * LAYER_GAP,
    zMax: level * LAYER_GAP + SHAPE_HEIGHT,
    unmapped: false,
    ...overrides,
  };
}

function renderPanel(props: {
  entries: readonly PhysicalLayerEntry[];
  loading?: boolean;
}): { calls: (ReadonlySet<string> | null)[]; rerender: (entries: readonly PhysicalLayerEntry[]) => void } {
  const calls: (ReadonlySet<string> | null)[] = [];
  const Tree = ({ entries, loading }: { entries: readonly PhysicalLayerEntry[]; loading?: boolean }) => (
    <I18nProvider initialLang="en">
      <PhysicalLayerPanel entries={entries} loading={loading} onVisibleChange={(names) => calls.push(names)} />
    </I18nProvider>
  );
  const view = render(<Tree entries={props.entries} loading={props.loading} />);
  return {
    calls,
    // 面板是无状态的：勾完之后要按父级会回传的新 entries 重绘，才能接着验第二步。
    rerender: (entries) => view.rerender(<Tree entries={entries} loading={props.loading} />),
  };
}

/** 取第 n 次回调的集合：根本没发生回调就是断言失败，不能当作 null 默默过。 */
function callAt(calls: readonly (ReadonlySet<string> | null)[], index: number): ReadonlySet<string> | null {
  const next = calls[index];
  if (next === undefined) throw new Error(`onVisibleChange call #${index + 1} never happened`);
  return next;
}

/** 按层名定位到它那一行，行内的「Only」才有唯一含义。 */
function rowOf(name: string): HTMLElement {
  const row = screen.getByText(name).closest("li");
  if (row === null) throw new Error(`row missing for ${name}`);
  return row as HTMLElement;
}

const sortedNames = (names: ReadonlySet<string> | null): string[] | null =>
  names === null ? null : [...names].sort();

const METAL = entry({ name: "Metal2", color: "#d32f2f", level: 3, gdsLayer: 10, gdsDatatype: 0, shapes: 5, vertices: 20, roles: { wire: 5 } });
const VIA = entry({
  name: "Via1", role: "via", color: "#8e24aa", level: 2, gdsLayer: 9, gdsDatatype: 0,
  shapes: 2, vertices: 8, roles: { via: 2 }, visible: false,
});
const POLY = entry({
  name: "poly", role: "wire", color: "#2e7d32", level: 1, gdsLayer: 5, gdsDatatype: 0,
  shapes: 1, vertices: 4, roles: { wire: 1, pin: 1 }, visible: false,
});

describe("PhysicalLayerPanel", () => {
  it("列出真正画出来的层，并原样带上掩膜色与计数", () => {
    renderPanel({ entries: [METAL, VIA] });

    expect(screen.getByText("Layers")).toBeTruthy();
    expect(screen.getByText("1/2 visible")).toBeTruthy();
    expect(screen.getByText("Metal2 10/0")).toBeTruthy();
    expect(screen.getByText("Via1 9/0")).toBeTruthy();
    expect(screen.getByText(/^5 shapes · 20 vertices/)).toBeTruthy();
    expect(screen.getByText(/^2 shapes · 8 vertices/)).toBeTruthy();
    // 颜色属于层映射表，不是主题：色块的 title 直接是那个 hex。
    expect(screen.getByTitle("#d32f2f")).toBeTruthy();
    expect(screen.getByTitle("#8e24aa")).toBeTruthy();
    // 「堆叠条不是膜厚」这句话常驻，不藏进 tooltip。
    expect(screen.getByText(/not film thickness/)).toBeTruthy();
  });

  it("同层多角色按小计降序展开", () => {
    renderPanel({
      entries: [entry({
        name: "Metal2", shapes: 12, vertices: 40,
        roles: { pin: 2, wire: 10 },
      })],
    });
    expect(screen.getByText(/wire 10 · pin 2/)).toBeTruthy();
  });

  it("层映射表里没有的层标出原始层号，不装作认识它", () => {
    renderPanel({
      entries: [entry({ name: "GDS 6/0", gdsLayer: 6, gdsDatatype: 0, unmapped: true, roles: { instance: 2 }, shapes: 2, vertices: 8 })],
    });

    // 层名已经是 `GDS 6/0`，行里不再重复一次 6/0。
    expect(screen.getByText("GDS 6/0")).toBeTruthy();
    expect(screen.queryByText("GDS 6/0 6/0")).toBeNull();
    expect(screen.getByTitle(/the label is the raw GDS layer\/datatype/)).toBeTruthy();
    expect(screen.getByText(/instance 2/)).toBeTruthy();
  });

  it("All / None / Defaults 分别给出全集、空集与 null（交回 defaultVisible）", () => {
    const { calls } = renderPanel({ entries: [METAL, VIA, POLY] });

    fireEvent.click(screen.getByRole("button", { name: "All" }));
    fireEvent.click(screen.getByRole("button", { name: "None" }));
    fireEvent.click(screen.getByRole("button", { name: "Defaults" }));

    expect(sortedNames(callAt(calls, 0))).toEqual(["Metal2", "Via1", "poly"]);
    expect(sortedNames(callAt(calls, 1))).toEqual([]);
    expect(callAt(calls, 2)).toBeNull();
  });

  it("勾选切换先把当前生效集合展开，只影响这一层", () => {
    // 初始只有 Metal2 可见：勾 Via1 应当得到「Metal2 + Via1」，而不是只回一个 Via1。
    const { calls, rerender } = renderPanel({ entries: [METAL, VIA, POLY] });

    fireEvent.click(screen.getByLabelText("Show layer Via1"));
    expect(sortedNames(callAt(calls, 0))).toEqual(["Metal2", "Via1"]);

    // 父级按这份集合回传后（两层都可见），再取消 Metal2 必须只留下 Via1。
    rerender([METAL, { ...VIA, visible: true }, POLY]);
    fireEvent.click(screen.getByLabelText("Show layer Metal2"));
    expect(sortedNames(callAt(calls, 1))).toEqual(["Via1"]);
  });

  it("Only 把该行单独隔离出来", () => {
    const { calls } = renderPanel({ entries: [METAL, VIA] });

    fireEvent.click(within(rowOf("Via1 9/0")).getByRole("button", { name: "Only" }));
    expect(sortedNames(callAt(calls, 0))).toEqual(["Via1"]);
    fireEvent.click(within(rowOf("Metal2 10/0")).getByRole("button", { name: "Only" }));
    expect(sortedNames(callAt(calls, 1))).toEqual(["Metal2"]);
  });

  it("还在下载与「解析后没有可绘制层」是两种说法", () => {
    renderPanel({ entries: [], loading: true });
    expect(screen.getByText("Layers appear once the layout body is parsed.")).toBeTruthy();
    expect(screen.queryByText("The parsed layout contains no drawable layer.")).toBeNull();
    // 没有行可操作时动作按钮必须禁用，而不是点下去什么也不发生。
    expect((screen.getByRole("button", { name: "All" }) as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByRole("button", { name: "Defaults" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("空数组是文件里确实没有可绘制层", () => {
    renderPanel({ entries: [] });
    expect(screen.getByText("The parsed layout contains no drawable layer.")).toBeTruthy();
    expect(screen.getByText("Layers")).toBeTruthy();
    // 计数位置留空而不是显示 0/0，避免读成「有零层被选中」。
    expect(screen.queryByText("0/0 visible")).toBeNull();
  });
});
