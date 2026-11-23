/**
 * 基准测量工具：只做采样与统计，不写任何结论。
 *
 * 所有数值都是当前浏览器里 `performance.now()` 的真实读数；
 * 页面把原始 JSON 打印出来，由人决定是否达标，代码不替数据说话。
 */

export interface Sample {
  n: number;
  avgMs: number;
  p50Ms: number;
  p95Ms: number;
  maxMs: number;
}

export function round(value: number, digits = 3): number {
  if (!Number.isFinite(value)) {
    return 0;
  }
  const factor = 10 ** digits;
  return Math.round(value * factor) / factor;
}

/** 最近秩法（nearest-rank）：小样本时比线性插值更诚实。 */
function pick(sorted: readonly number[], quantile: number): number {
  if (sorted.length === 0) {
    return 0;
  }
  const rank = Math.ceil(quantile * sorted.length);
  const index = Math.min(sorted.length - 1, Math.max(0, rank - 1));
  return sorted[index] ?? 0;
}

export function summarize(values: readonly number[]): Sample {
  if (values.length === 0) {
    return { n: 0, avgMs: 0, p50Ms: 0, p95Ms: 0, maxMs: 0 };
  }
  const sorted = [...values].sort((a, b) => a - b);
  const total = sorted.reduce((sum, value) => sum + value, 0);
  return {
    n: sorted.length,
    avgMs: round(total / sorted.length),
    p50Ms: round(pick(sorted, 0.5)),
    p95Ms: round(pick(sorted, 0.95)),
    maxMs: round(sorted[sorted.length - 1] ?? 0),
  };
}

export function timeOnce<T>(fn: () => T): { value: T; ms: number } {
  const start = performance.now();
  const value = fn();
  return { value, ms: round(performance.now() - start) };
}

/** 重复执行并返回每次的毫秒数；不做预热，调用方自己决定语义。 */
export function timeEach(times: number, fn: (index: number) => void): number[] {
  const samples: number[] = [];
  for (let index = 0; index < times; index += 1) {
    const start = performance.now();
    fn(index);
    samples.push(performance.now() - start);
  }
  return samples;
}

/** 把总量换算成单次耗时（毫秒），用于循环 400 次命中测试这类场景。 */
export function perOpMs(totalMs: number, runs: number): number {
  return runs <= 0 ? 0 : round(totalMs / runs, 4);
}
