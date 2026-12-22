/**
 * 层面板：物理版图的层列表（掩膜色 / 角色 / 真实计数 / 堆叠 / 可见性）。
 *
 * 单一数据源是 `physicalLayerEntries` 的输出——也就是画面上**真正画出来**的那些层，
 * 而不是 `design.layers` 原始表。面板与渲染器共用同一份计算，因此不可能出现
 * 「列了却没画」或「画了却没列」。
 *
 * 三条口径：
 * 1. 颜色是掩膜色（`lib/physical/layers.ts` 内置表，逐条抄自真实 `layers.map`），
 *    属于数据而不是主题，因此这里原样显示，不跟随深浅色变化；
 * 2. `unmapped` 行表示该 `layer/datatype` 不在层映射表里，界面上的名字是
 *    `GDS 6/0` 形式的**标签**而非层名，必须标出来，不能装作认识它；
 * 3. 堆叠条只反映 `level` 顺序与示意层高，**不是真实膜厚**（DEF/GDS 里没有工艺
 *    厚度数据），抬头那句提示常驻，不藏进 tooltip。
 */
import { useT, useTf } from "../../i18n/I18nContext";
import type { PhysicalShapeRole } from "../../lib/physical/model";
import type { PhysicalLayerEntry } from "../../lib/physical/physicalScene";

/** 角色英文枚举 → i18n 键后缀（与 `PhysicalShapeRole` 一一对应，新增角色会在此处编译报错）。 */
const ROLE_KEYS: Readonly<Record<PhysicalShapeRole, string>> = {
  "die-area": "phys.shape.die-area",
  instance: "phys.shape.instance",
  device: "phys.shape.device",
  wire: "phys.shape.wire",
  via: "phys.shape.via",
  pin: "phys.shape.pin",
  fill: "phys.shape.fill",
  text: "phys.shape.text",
};

/** 该层上各角色的小计，例如 `wire 5618 · pin 22`（Metal2 同时承载走线与引脚）。 */
function roleBreakdown(entry: PhysicalLayerEntry, t: (key: string) => string): string {
  return (Object.entries(entry.roles) as Array<[PhysicalShapeRole, number | undefined]>)
    .filter(([, count]) => (count ?? 0) > 0)
    .sort((a, b) => (b[1] ?? 0) - (a[1] ?? 0))
    .map(([role, count]) => `${t(ROLE_KEYS[role])} ${count}`)
    .join(" · ");
}

/**
 * 行标签：已知层补上 ` l/d` 便于对照工艺层表；未映射层的名字本身就是
 * `GDS 6/0`，再重复一次后缀只会把行挤满，因此只在名字里没有时追加。
 */
function layerLabel(entry: PhysicalLayerEntry): string {
  if (entry.gdsLayer === null || entry.gdsLayer === undefined) return entry.name;
  const raw = `${entry.gdsLayer}/${entry.gdsDatatype ?? 0}`;
  return entry.name.includes(raw) ? entry.name : `${entry.name}  ${raw}`;
}

export function PhysicalLayerPanel({
  entries, loading = false, onVisibleChange,
}: {
  /** 空的非 undefined 数组 = 文件里确实没有可渲染层；与 `loading` 是两种不同显示。 */
  entries: readonly PhysicalLayerEntry[];
  loading?: boolean;
  onVisibleChange: (names: ReadonlySet<string> | null) => void;
}) {
  const t = useT();
  const tf = useTf();

  const visibleNames = entries.filter((entry) => entry.visible).map((entry) => entry.name);
  const allNames = entries.map((entry) => entry.name);
  const maxTop = Math.max(1, ...entries.map((entry) => entry.zMax));

  const setVisible = (names: readonly string[]): void => onVisibleChange(new Set(names));

  return (
    <div className="stack" style={{ gap: "6px" }}>
      <div style={{ display: "flex", alignItems: "baseline", justifyContent: "space-between", gap: "8px", flexWrap: "wrap" }}>
        <strong style={{ fontSize: "0.8125rem" }}>{t("phys.layers.title")}</strong>
        <span className="muted" style={{ fontSize: "0.75rem" }}>
          {entries.length === 0 ? "" : tf("phys.layers.count", { visible: visibleNames.length, total: entries.length })}
        </span>
      </div>

      <div className="row" style={{ gap: "6px", fontSize: "0.75rem" }}>
        <button type="button" onClick={() => setVisible(allNames)} disabled={entries.length === 0}>
          {t("phys.layers.all")}
        </button>
        <button type="button" onClick={() => setVisible([])} disabled={entries.length === 0}>
          {t("phys.layers.none")}
        </button>
        {/* 「默认」= 交回 null，让渲染器按各层 defaultVisible 决定，而不是记住一份当前选择。 */}
        <button type="button" onClick={() => onVisibleChange(null)} disabled={entries.length === 0}>
          {t("phys.layers.defaults")}
        </button>
      </div>

      {loading ? (
        <p className="muted" style={{ margin: 0, fontSize: "0.75rem" }}>{t("phys.layers.loading")}</p>
      ) : entries.length === 0 ? (
        <p className="muted" style={{ margin: 0, fontSize: "0.75rem" }}>{t("phys.layers.empty")}</p>
      ) : (
        <ul style={{ listStyle: "none", margin: 0, padding: 0, fontSize: "0.75rem", display: "grid", gap: "3px" }}>
          {entries.map((entry) => (
            <li
              key={entry.name}
              style={{
                display: "grid", gridTemplateColumns: "auto auto 1fr auto", alignItems: "center", gap: "6px",
                borderTop: "1px solid var(--border)", paddingTop: "3px",
              }}
            >
              <input
                type="checkbox"
                aria-label={`${t("phys.layers.togglePrefix")} ${entry.name}`}
                checked={entry.visible}
                onChange={() => setVisible(
                  // 从「默认」切到具体集合时，先把当前生效的可见层展开，否则勾一层会把
                  // 其余层按 defaultVisible 判定，出现「只勾了一个却出来好几层」的错觉。
                  entry.visible
                    ? visibleNames.filter((name) => name !== entry.name)
                    : [...visibleNames, entry.name],
                )}
              />
              <span
                style={{
                  width: "12px", height: "12px", borderRadius: "3px", background: entry.color,
                  border: "1px solid var(--border)", flex: "none",
                  opacity: entry.visible ? 1 : 0.35,
                }}
                title={entry.color}
              />
              <span style={{ display: "grid", gap: "1px", minWidth: 0 }}>
                <span style={{ fontFamily: "ui-monospace, monospace", overflowWrap: "anywhere" }}>
                  {layerLabel(entry)}
                  {entry.unmapped ? <span title={t("phys.layers.unmapped")}> ⚠</span> : null}
                </span>
                <span className="muted">
                  {tf("phys.layers.shapes", { shapes: entry.shapes, vertices: entry.vertices })}
                  {` · ${roleBreakdown(entry, t)}`}
                </span>
              </span>
              <span style={{ display: "flex", alignItems: "center", gap: "6px" }}>
                {/* 堆叠条：横向位置=层的起始高度，宽度=示意层高。真实膜厚不存在，见文件头第 3 条。 */}
                <span
                  aria-hidden="true"
                  style={{
                    position: "relative", display: "block", width: "56px", height: "6px",
                    background: "var(--surface-alt)", borderRadius: "3px", overflow: "hidden",
                  }}
                  title={`${entry.zMin.toFixed(0)} → ${entry.zMax.toFixed(0)}`}
                >
                  <span style={{
                    position: "absolute", top: 0, bottom: 0,
                    left: `${Math.min(98, (entry.zMin / maxTop) * 100)}%`,
                    width: `${Math.max(2, ((entry.zMax - entry.zMin) / maxTop) * 100)}%`,
                    background: entry.color,
                  }} />
                </span>
                <button
                  type="button"
                  style={{ fontSize: "0.6875rem", padding: "1px 5px" }}
                  onClick={() => setVisible([entry.name])}
                  title={tf("phys.layers.only", { name: entry.name })}
                >
                  {t("phys.layers.only.short")}
                </button>
              </span>
            </li>
          ))}
        </ul>
      )}

      <p className="muted" style={{ margin: 0, fontSize: "0.6875rem" }}>{t("phys.layers.stackHint")}</p>
    </div>
  );
}
