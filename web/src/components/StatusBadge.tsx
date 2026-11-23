/** 状态徽章：颜色只表示严重程度，文案保留服务端原值。 */
import { statusLabel, statusTone } from "../lib/stages";

export function StatusBadge({ status }: { status: string }) {
  return <span className={`badge badge-${statusTone(status)}`}>{statusLabel(status)}</span>;
}
