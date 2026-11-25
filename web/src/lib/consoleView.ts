/** 控制台只格式化已记录的小数据，不从状态、静态注册或全局配置补造执行结论。 */
import type { DesignView, RunSummary } from "../api/types";

export function designName(design: Pick<DesignView, "design" | "display_name">): string {
  return design.display_name || design.design;
}

export function countsLine(counts: string | null): string {
  if (!counts) return "No simulation counts recorded";
  const parts: string[] = [];
  for (const match of counts.matchAll(/(visible|hidden): tests=(\d+) failures=(\d+) skipped=(\d+)/g)) {
    const tests = Number(match[2]), failures = Number(match[3]), skipped = Number(match[4]);
    if (failures + skipped > tests) continue;
    parts.push(`${match[1] === "visible" ? "Public" : "Hidden"} ${tests - failures - skipped}/${tests}`
      + (skipped ? ` (${skipped} skipped)` : ""));
  }
  return parts.join(" · ") || "Simulation counts are not in the current format";
}

export function relativeTime(iso: string, now = Date.now()): string {
  const time = Date.parse(iso);
  if (!Number.isFinite(time)) return "Time not recorded";
  const seconds = Math.floor((now - time) / 1000);
  if (seconds < 0) return "Scheduled";
  if (seconds < 60) return "Just now";
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ago`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)}h ago`;
  return `${Math.floor(seconds / 86400)}d ago`;
}

export function failedRun(run: RunSummary): boolean {
  return ["FAILED", "BLOCKED", "ERROR", "INTERRUPTED"].includes(run.status);
}
