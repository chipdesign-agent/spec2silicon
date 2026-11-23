/** 展示用的格式化工具：只做呈现，不改变任何结论。 */

export function formatDurationSeconds(seconds: number): string {
  const safe = Number.isFinite(seconds) ? Math.max(0, Math.floor(seconds)) : 0;
  if (safe < 60) {
    return `${safe}s`;
  }
  if (safe < 3600) {
    const minutes = Math.floor(safe / 60);
    const rest = safe % 60;
    return `${minutes}m ${String(rest).padStart(2, "0")}s`;
  }
  const hours = Math.floor(safe / 3600);
  const minutes = Math.floor((safe % 3600) / 60);
  return `${hours}h ${String(minutes).padStart(2, "0")}m`;
}

/** 返回已运行/已结束的秒数；缺开始时间时返回 null（不编造耗时）。 */
export function elapsedSeconds(
  startIso: string | null,
  endIso: string | null,
  now: number = Date.now(),
): number | null {
  if (!startIso) {
    return null;
  }
  const start = Date.parse(startIso);
  if (Number.isNaN(start)) {
    return null;
  }
  const end = endIso ? Date.parse(endIso) : now;
  if (Number.isNaN(end)) {
    return null;
  }
  return Math.max(0, (end - start) / 1000);
}

export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes < 0) {
    return "n/a";
  }
  if (bytes < 1024) {
    return `${bytes} B`;
  }
  const units = ["KiB", "MiB", "GiB"];
  let value = bytes / 1024;
  let index = 0;
  while (value >= 1024 && index < units.length - 1) {
    value /= 1024;
    index += 1;
  }
  return `${value.toFixed(value >= 100 ? 0 : 1)} ${units[index] ?? "KiB"}`;
}

export function formatTimestamp(iso: string | null): string {
  if (!iso) {
    return "—";
  }
  const parsed = Date.parse(iso);
  if (Number.isNaN(parsed)) {
    return iso;
  }
  return new Date(parsed).toLocaleString();
}

export function shortChecksum(checksum: string | null | undefined): string {
  if (!checksum) {
    return "—";
  }
  const bare = checksum.startsWith("sha256:") ? checksum.slice("sha256:".length) : checksum;
  return bare.slice(0, 12);
}

/** total === 0 时显示 n/a：服务端不把"没有可覆盖点"算成 0%。 */
export function formatPercent(percent: number | null): string {
  return percent === null ? "n/a" : `${percent.toFixed(1)}%`;
}

export function formatCount(value: number | null, unit: string): string {
  return value === null ? "n/a" : `${value} ${unit}`;
}
