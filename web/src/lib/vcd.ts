/**
 * VCD 波形解析：只支持单文件，信号数与变化点都有硬上限。
 *
 * 超限一律截断并在结果里置标记，由 UI 显式告知；不静默丢数据，
 * 也不尝试流式解析多个 dump 文件。
 */
export const MAX_VCD_SIGNALS = 48;
export const MAX_VCD_CHANGES = 200_000;
export const MAX_VCD_BYTES = 8 * 1024 * 1024;
export const DEFAULT_WINDOW_STEPS = 400;
export const WINDOW_STEP_CHOICES = [100, 400, 2000] as const;

export interface VcdSignal {
  /** VCD 内部标识符（$var 的第四个字段），不是信号名。 */
  id: string;
  /** 扁平化名称，如 ``fifo.dout[7:0]``。 */
  name: string;
  width: number;
  isBus: boolean;
}

export interface VcdTransition {
  /** 仿真时间，单位由 ``timescale`` 决定。 */
  t: number;
  /** 原始位串；x/z 原样保留，长度可能短于 width。 */
  bits: string;
}

export interface VcdTrace {
  timescale: string;
  signals: VcdSignal[];
  transitions: Map<string, VcdTransition[]>;
  /** 出现过的所有时间点，升序去重。 */
  timeAxis: number[];
  /** 文件里声明的信号总数（含被截断的部分）。 */
  totalSignals: number;
  signalsTruncated: boolean;
  transitionsTruncated: boolean;
  endTime: number;
}

export interface VcdWindow {
  times: number[];
  startIdx: number;
  t0: number;
  t1: number;
}

const BINARY = /^[01]+$/;
const BIT_CHARS = "01xXzZ";

/** 把 VCD 位串转成便于阅读的标签；纯二进制按十六进制显示。 */
export function busLabel(bits: string): string {
  if (bits === "") {
    return "?";
  }
  if (bits.length <= 64 && BINARY.test(bits)) {
    return `0x${BigInt(`0b${bits}`).toString(16).toUpperCase()}`;
  }
  return bits.toLowerCase();
}

/** 取 ``t`` 时刻（含）之前的最后一个值；找不到返回空串。 */
export function bitsAt(list: readonly VcdTransition[], t: number): string {
  let lo = 0;
  let hi = list.length - 1;
  let found = "";
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    const item = list[mid];
    if (!item) {
      break;
    }
    if (item.t <= t) {
      found = item.bits;
      lo = mid + 1;
    } else {
      hi = mid - 1;
    }
  }
  return found;
}

/** 固定时间窗：按时间点个数切一段，窗口宽度不变。 */
export function sliceWindow(trace: VcdTrace, startIdx: number, count: number): VcdWindow {
  const total = trace.timeAxis.length;
  if (total === 0) {
    return { times: [], startIdx: 0, t0: 0, t1: 1 };
  }
  const safeStart = Math.min(Math.max(0, Math.trunc(startIdx)), total - 1);
  const width = Math.max(1, Math.trunc(count));
  const times = trace.timeAxis.slice(safeStart, Math.min(total, safeStart + width));
  const t0 = times[0] ?? 0;
  const last = times[times.length - 1] ?? t0;
  return { times, startIdx: safeStart, t0, t1: last > t0 ? last : t0 + 1 };
}

/** 信号在某时刻的取值快照；bits 原样保留 x/z，空串表示该时刻前没有任何变化。 */
export interface SignalValue {
  name: string;
  bits: string;
  /** 总线转十六进制，单比特原样。 */
  label: string;
  isBus: boolean;
}

/** 离 ``t`` 最近的时间点下标；空轴返回 -1，等距时取左侧。 */
export function nearestTimeIndex(timeAxis: readonly number[], t: number): number {
  if (timeAxis.length === 0) {
    return -1;
  }
  let lo = 0;
  let hi = timeAxis.length - 1;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if ((timeAxis[mid] ?? 0) < t) {
      lo = mid + 1;
    } else {
      hi = mid;
    }
  }
  // lo 是第一个 >= t 的下标，再与左邻比较取更近的一侧。
  const left = lo - 1;
  if (left < 0) {
    return lo;
  }
  const leftGap = t - (timeAxis[left] ?? 0);
  const rightGap = (timeAxis[lo] ?? 0) - t;
  return leftGap <= rightGap ? left : lo;
}

/** 画布 x 换算成仿真时间；超出绘图区时夹紧到两端，不产生窗口外的读数。 */
export function timeAtX(x: number, plotX: number, plotW: number, t0: number, t1: number): number {
  if (plotW <= 0) {
    return t0;
  }
  const ratio = Math.min(1, Math.max(0, (x - plotX) / plotW));
  return t0 + ratio * (t1 - t0);
}

/** 取 ``t`` 时刻每个信号（含）之前的最后取值。 */
export function valuesAt(
  trace: VcdTrace,
  t: number,
  signals: readonly VcdSignal[] = trace.signals,
): SignalValue[] {
  return signals.map((signal) => {
    const bits = bitsAt(trace.transitions.get(signal.id) ?? [], t);
    return {
      name: signal.name,
      bits,
      label: bits === "" ? "?" : signal.isBus ? busLabel(bits) : bits,
      isBus: signal.isBus,
    };
  });
}

/** 按扁平信号名过滤，大小写不敏感；空查询原样返回全部信号。 */
export function filterSignals(signals: readonly VcdSignal[], query: string): VcdSignal[] {
  const needle = query.trim().toLowerCase();
  if (!needle) {
    return [...signals];
  }
  return signals.filter((signal) => signal.name.toLowerCase().includes(needle));
}

/** 取最内层 scope（最后一个 ``.`` 之前）；没有前缀返回空串。 */
export function scopeOf(name: string): string {
  const dot = name.lastIndexOf(".");
  return dot === -1 ? "" : name.slice(0, dot);
}

export interface SignalScope {
  /** 空串代表顶层（VCD 声明时不在任何 scope 里）。 */
  scope: string;
  count: number;
}

/** 按 scope 分组，保持信号在文件里的首次出现顺序。 */
export function scopeGroups(signals: readonly VcdSignal[]): SignalScope[] {
  const order: string[] = [];
  const counts = new Map<string, number>();
  for (const signal of signals) {
    const scope = scopeOf(signal.name);
    const current = counts.get(scope);
    if (current === undefined) {
      order.push(scope);
      counts.set(scope, 1);
    } else {
      counts.set(scope, current + 1);
    }
  }
  return order.map((scope) => ({ scope, count: counts.get(scope) ?? 0 }));
}

/** 只看某个 scope；``null`` 表示不过滤。 */
export function filterByScope(
  signals: readonly VcdSignal[],
  scope: string | null,
): VcdSignal[] {
  if (scope === null) {
    return [...signals];
  }
  return signals.filter((signal) => scopeOf(signal.name) === scope);
}

/** 时间轴上向前/向后一个时间点；越界返回 null，由调用方决定是否夹紧。 */
export function stepTime(
  timeAxis: readonly number[],
  t: number,
  direction: 1 | -1,
): number | null {
  const index = nearestTimeIndex(timeAxis, t);
  if (index < 0) {
    return null;
  }
  return timeAxis[index + direction] ?? null;
}

interface ParseState {
  signals: VcdSignal[];
  transitions: Map<string, VcdTransition[]>;
  timeAxis: number[];
  totalSignals: number;
  signalsTruncated: boolean;
  transitionsTruncated: boolean;
  changeCount: number;
  maxSignals: number;
  maxChanges: number;
}

/** 解析上限，测试可注入较小的值；生产一律用模块常量。 */
export interface VcdLimits {
  maxSignals?: number;
  maxChanges?: number;
}

function addChange(state: ParseState, id: string, t: number, bits: string): void {
  if (state.transitionsTruncated) {
    return;
  }
  const list = state.transitions.get(id);
  if (!list) {
    return;
  }
  const last = list[list.length - 1];
  if (last && last.t === t && last.bits === bits) {
    return;
  }
  state.changeCount += 1;
  if (state.changeCount > state.maxChanges) {
    state.transitionsTruncated = true;
    return;
  }
  list.push({ t, bits });
}

function noteTime(state: ParseState, t: number): void {
  const last = state.timeAxis[state.timeAxis.length - 1];
  if (last === t) {
    return;
  }
  state.timeAxis.push(t);
}

function declareSignal(
  state: ParseState,
  scope: readonly string[],
  id: string,
  name: string,
  width: number,
): void {
  state.totalSignals += 1;
  if (state.signals.length >= state.maxSignals) {
    state.signalsTruncated = true;
    return;
  }
  state.signals.push({
    id,
    name: [...scope, name].join("."),
    width,
    isBus: width > 1,
  });
  state.transitions.set(id, []);
}

/** 解析单文件 VCD。空输入或只有头部时返回空的 trace，不抛异常。 */
export function parseVcd(text: string, limits: VcdLimits = {}): VcdTrace {
  const state: ParseState = {
    signals: [],
    transitions: new Map<string, VcdTransition[]>(),
    timeAxis: [],
    totalSignals: 0,
    signalsTruncated: false,
    transitionsTruncated: false,
    changeCount: 0,
    maxSignals: limits.maxSignals ?? MAX_VCD_SIGNALS,
    maxChanges: limits.maxChanges ?? MAX_VCD_CHANGES,
  };
  const scope: string[] = [];
  const timescaleParts: string[] = [];
  let pending: "timescale" | "skip" | null = null;
  let currentTime = 0;

  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trim();
    if (line === "") {
      continue;
    }

    if (pending === "timescale") {
      const body = line.replace(/\$end/g, "").trim();
      if (body !== "") {
        timescaleParts.push(body);
      }
      if (line.includes("$end")) {
        pending = null;
      }
      continue;
    }
    if (pending === "skip") {
      if (line.includes("$end")) {
        pending = null;
      }
      continue;
    }

    const first = line.charAt(0);

    if (first === "$") {
      const parts = line.split(/\s+/);
      const keyword = parts[0] ?? "";
      const closed = parts.includes("$end");
      switch (keyword) {
        case "$timescale": {
          const body = parts.slice(1).filter((part) => part !== "$end").join(" ");
          if (body !== "") {
            timescaleParts.push(body);
          }
          if (!closed) {
            pending = "timescale";
          }
          break;
        }
        case "$comment":
        case "$date":
        case "$version":
          if (!closed) {
            pending = "skip";
          }
          break;
        case "$scope": {
          const name = parts[2];
          if (name !== undefined && name !== "$end") {
            scope.push(name);
          }
          break;
        }
        case "$upscope":
          scope.pop();
          break;
        case "$var": {
          const width = Number.parseInt(parts[2] ?? "1", 10);
          const id = parts[3];
          const rawName = parts[4];
          const rangeTok = parts[5];
          if (id === undefined || rawName === undefined) {
            break;
          }
          const hasOwnRange = rawName.includes("[");
          const range = rangeTok !== undefined && rangeTok.startsWith("[") ? rangeTok : "";
          const name = hasOwnRange || range === "" ? rawName : `${rawName}${range}`;
          declareSignal(state, scope, id, name, Number.isFinite(width) && width > 0 ? width : 1);
          break;
        }
        default:
          break;
      }
      continue;
    }

    if (first === "#") {
      const t = Number(line.slice(1));
      if (Number.isFinite(t)) {
        currentTime = t;
        noteTime(state, t);
      }
      continue;
    }

    if (state.transitionsTruncated) {
      continue;
    }

    if (first === "b" || first === "B") {
      const space = line.lastIndexOf(" ");
      if (space > 0) {
        const bits = line.slice(1, space);
        const id = line.slice(space + 1).trim();
        if (id !== "") {
          addChange(state, id, currentTime, bits);
        }
      }
      continue;
    }

    if (first === "r") {
      // 实数信号不参与本查看器（当前设计没有 real 端口）。
      continue;
    }

    if (BIT_CHARS.includes(first)) {
      const id = line.slice(1).trim();
      if (id !== "") {
        addChange(state, id, currentTime, first.toLowerCase());
      }
    }
  }

  const lastTime = state.timeAxis[state.timeAxis.length - 1];
  return {
    timescale: timescaleParts.join(" "),
    signals: state.signals,
    transitions: state.transitions,
    timeAxis: state.timeAxis,
    totalSignals: state.totalSignals,
    signalsTruncated: state.signalsTruncated,
    transitionsTruncated: state.transitionsTruncated,
    endTime: lastTime ?? 0,
  };
}
