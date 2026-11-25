/** 注册表驱动的设计摘要；目录与向导共享，不包含路径、指纹或私有测试内容。 */
import type { DesignView, RunSummary } from "../api/types";
import { countsLine, designName } from "../lib/consoleView";
import { StatusBadge } from "./StatusBadge";

export const DIFFICULTY_LABELS = { beginner: "Beginner", basic: "Basic", intermediate: "Intermediate", advanced: "Advanced" } as const;

interface Props {
  design: DesignView;
  /** undefined = 调用方未查最近运行；null = 已查且无记录。不能把“未查”说成“没有记录”。 */
  latest?: RunSummary | null;
  selected?: boolean;
  onSelect?: () => void;
  onDetails?: () => void;
  onNewRun?: () => void;
}

export function DesignCard({ design, latest, selected, onSelect, onDetails, onNewRun }: Props) {
  const content = <>
    <span className="design-title">{designName(design)}</span>
    <span className="muted">{design.summary || design.design}</span>
    {design.difficulty ? <span className="badge badge-info">{DIFFICULTY_LABELS[design.difficulty]}</span> : null}
    <span className="muted">{design.visible_tests} public · {design.hidden_tests} hidden tests (private)</span>
    {latest === undefined ? null : latest
      ? <><StatusBadge status={latest.status} /><span className="muted">{countsLine(latest.counts)}</span></>
      : <span className="muted">No recent run recorded</span>}
  </>;
  if (onSelect) return <label className={`design-card${selected ? " design-card-selected" : ""}`}>
    <input type="radio" name="design" aria-label={designName(design)} checked={selected ?? false} onChange={onSelect} />
    {content}
  </label>;
  return <article className="design-card">
    {content}
    <div className="row">
      <button type="button" className="button button-primary" onClick={onNewRun}>New run</button>
      <button type="button" className="button" onClick={onDetails}>Details</button>
    </div>
  </article>;
}
