/** 工具徽章（Canvas）：未绑定/已选择/实际执行/回退四态，从不暗示 PASS。 */
import type { CanvasToolBadgeV3 } from "../../api/enterprise";
import { toolDetail, toolStateLabel, toolStateTone } from "../../lib/canvas";

/** ``label`` 只覆盖可见文案，不改变状态语义；用于更直白的只读页措辞。 */
export function CanvasToolBadge({ tool, label }: { tool: CanvasToolBadgeV3; label?: string }) {
  const detail = toolDetail(tool);
  return (
    <span className={`badge badge-${toolStateTone(tool)}`} title={detail || "No tool binding recorded."}>
      {label ?? toolStateLabel(tool)}
    </span>
  );
}
