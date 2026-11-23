/**
 * 资源面板（C 批）：展示受管 execution 的 approved / observed 与 2s 采样。
 *
 * 诚实边界：`sampled` 只代表 docker stats 的离散采样，不是内核统计峰值；
 * 缺失字段显示 unknown，不补 0、不推测。
 */
import type { ExecutionMetricsV3, ResourceSampleV3 } from "../api/enterprise";
import { Panel } from "./Panel";

interface ResourcePanelProps {
  metrics: ExecutionMetricsV3 | null;
  loading?: boolean;
  error?: string | null;
  onRefresh?: () => void;
}

function value(value: number | null | undefined, unit = ""): string {
  if (value === null || value === undefined) {
    return "unknown";
  }
  return `${value}${unit}`;
}

function Sparkline({ points, max, label }: { points: number[]; max: number; label: string }) {
  if (points.length === 0) {
    return <p className="muted">No samples.</p>;
  }
  const ceiling = max > 0 ? max : 1;
  const step = points.length > 1 ? 100 / (points.length - 1) : 100;
  const path = points
    .map((point, index) => {
      const x = (index * step).toFixed(2);
      const y = (28 - Math.min(1, Math.max(0, point / ceiling)) * 26 - 1).toFixed(2);
      return `${x},${y}`;
    })
    .join(" ");
  return (
    <figure className="sparkline">
      <svg viewBox="0 0 100 28" preserveAspectRatio="none" role="img" aria-label={label}>
        <polyline points={path} fill="none" strokeWidth="1.2" />
      </svg>
      <figcaption className="muted">
        {label} · {points.length} 点 · 上限 {ceiling}
      </figcaption>
    </figure>
  );
}

function series(samples: ResourceSampleV3[], pick: (item: ResourceSampleV3) => number | null) {
  return samples
    .map((item) => pick(item))
    .filter((item): item is number => item !== null);
}

export function ResourcePanel({ metrics, loading, error, onRefresh }: ResourcePanelProps) {
  const execution = metrics?.execution ?? null;
  const samples = metrics?.samples ?? [];
  const cpu = series(samples, (item) => item.cpu_percent);
  const memory = series(samples, (item) => item.memory_used_mib);
  const sampledMax = samples.some((item) => item.sampled_max);

  return (
    <Panel
      title="Resources"
      hint="2s 采样值，不是内核峰值；缺失字段显示 unknown。"
      actions={
        onRefresh ? (
          <button type="button" className="button" onClick={onRefresh} disabled={loading}>
            {loading ? "Refreshing…" : "Refresh"}
          </button>
        ) : undefined
      }
    >
      {error ? <p className="inline-error">{error}</p> : null}
      {!execution ? (
        <p className="muted">{loading ? "Loading execution…" : "No managed execution for this run."}</p>
      ) : (
        <div className="resource-panel">
          <dl className="resource-grid">
            <div>
              <dt>State</dt>
              <dd>{execution.state}</dd>
            </div>
            <div>
              <dt>Exit code</dt>
              <dd>{value(execution.exit_code)}</dd>
            </div>
            <div>
              <dt>Failure</dt>
              <dd>{execution.failure_class ?? "none"}</dd>
            </div>
            <div>
              <dt>OOM killed</dt>
              <dd>
                {execution.oom_killed === null ? "unknown" : execution.oom_killed ? "yes" : "no"}
              </dd>
            </div>
            <div>
              <dt>Approved</dt>
              <dd>
                {execution.approved_cpus} CPU / {execution.approved_memory_mib} MiB
              </dd>
            </div>
            <div>
              <dt>Observed</dt>
              <dd>
                {value(execution.observed_cpus, " CPU")} /{" "}
                {value(execution.observed_memory_mib, " MiB")}
              </dd>
            </div>
            <div>
              <dt>Image</dt>
              <dd className="mono">{execution.image_id.slice(0, 19)}</dd>
            </div>
            <div>
              <dt>Log</dt>
              <dd>{execution.log_available ? "available" : "not captured"}</dd>
            </div>
          </dl>
          <Sparkline points={cpu} max={Math.max(execution.approved_cpus * 100, 100)} label="CPU %" />
          <Sparkline
            points={memory}
            max={Math.max(execution.approved_memory_mib, 1)}
            label="Memory MiB"
          />
          <p className="muted">
            Highest CPU: {value(metrics?.highest_cpu_percent ?? null, "%")} · Highest memory:{" "}
            {value(metrics?.highest_memory_mib ?? null, " MiB")}
            {sampledMax ? " · 含区间最大值样本" : ""}
          </p>
          <p className="muted">Peak basis: {metrics?.peak_basis ?? "sampled"}</p>
        </div>
      )}
    </Panel>
  );
}
