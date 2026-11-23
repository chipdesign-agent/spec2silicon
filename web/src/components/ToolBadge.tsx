/**
 * 工具来源徽章（D 批）：只说明"选了哪个登记工具、证据状态如何"。
 *
 * 绑定成功不代表验证通过：这里不渲染 PASS/FAIL，最终结论仍以 results.xml、
 * 覆盖率报告与 sby status 为准。回退、未知健康与失效绑定必须显式标注。
 */
import type { RouteDecisionViewV3, ToolBindingViewV3 } from "../api/enterprise";
import type { Tone } from "../lib/stages";

export interface ToolBadgeInfo {
  entryId: string;
  revision?: number | null;
  ecosystem?: string;
  sourceKind?: string;
  adapter?: string;
  health?: string;
  signoff?: boolean;
  fallback?: boolean;
  requestedEntryId?: string | null;
  fallbackReason?: string;
  invalidReason?: string;
}

/** 路由结论里的实际选中项；没有选中时返回 null（由调用方展示淘汰原因）。 */
export function toolBadgeFromSelection(decision: RouteDecisionViewV3): ToolBadgeInfo | null {
  const selected = decision.selected;
  if (selected === null) {
    return null;
  }
  return {
    entryId: selected.entry_id,
    revision: selected.revision,
    ecosystem: selected.ecosystem,
    sourceKind: selected.source_kind,
    adapter: `${selected.adapter}/${selected.parser}`,
    health: selected.health,
    signoff: selected.signoff,
    fallback: decision.fallback,
    requestedEntryId: decision.requested_entry_id,
    fallbackReason: decision.fallback_reason,
  };
}

/** 运行绑定行；失效历史仍然展示，只是标成 invalidated。 */
export function toolBadgeFromBinding(binding: ToolBindingViewV3): ToolBadgeInfo {
  return {
    entryId: binding.entry_id,
    revision: binding.revision,
    fallback: binding.fallback,
    requestedEntryId: binding.requested_entry_id,
    fallbackReason: binding.fallback_reason,
    invalidReason: binding.invalid_reason,
  };
}

function badgeTone(tool: ToolBadgeInfo): Tone {
  if (tool.invalidReason) {
    return "muted";
  }
  if (tool.fallback) {
    return "warn";
  }
  if (tool.health === "unhealthy") {
    return "bad";
  }
  if (tool.health === "degraded" || tool.health === "unknown") {
    return "warn";
  }
  if (tool.health === "healthy") {
    return "ok";
  }
  return "info";
}

function healthTone(health: string): Tone {
  switch (health) {
    case "healthy":
      return "ok";
    case "degraded":
      return "warn";
    case "unhealthy":
      return "bad";
    default:
      return "muted";
  }
}

function badgeLabel(tool: ToolBadgeInfo): string {
  return tool.revision == null ? tool.entryId : `${tool.entryId}@r${tool.revision}`;
}

function badgeTitle(tool: ToolBadgeInfo): string {
  const parts = [
    tool.sourceKind,
    tool.ecosystem,
    tool.adapter,
    tool.health ? `health ${tool.health}` : "",
  ].filter((part): part is string => Boolean(part));
  if (tool.fallback && tool.requestedEntryId) {
    parts.push(
      `fallback from ${tool.requestedEntryId}${tool.fallbackReason ? `: ${tool.fallbackReason}` : ""}`,
    );
  }
  if (tool.invalidReason) {
    parts.push(`invalidated: ${tool.invalidReason}`);
  }
  parts.push("binding does not imply PASS");
  return parts.join(" · ");
}

export function ToolBadge({ tool }: { tool: ToolBadgeInfo }) {
  return (
    <span className="row">
      <span className={`badge badge-${badgeTone(tool)}`} title={badgeTitle(tool)}>
        {badgeLabel(tool)}
      </span>
      {tool.fallback ? (
        <span className="badge badge-warn" title={tool.fallbackReason || "explicit fallback"}>
          fallback
        </span>
      ) : null}
      {tool.health ? (
        <span className={`badge badge-${healthTone(tool.health)}`}>health {tool.health}</span>
      ) : null}
      {tool.signoff ? <span className="badge badge-info">signoff</span> : null}
      {tool.invalidReason ? (
        <span className="badge badge-muted" title={tool.invalidReason}>
          invalidated
        </span>
      ) : null}
    </span>
  );
}
