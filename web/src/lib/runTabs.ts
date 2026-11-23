/**
 * 运行详情页的页签与 URL 参数规则。
 *
 * 抽成纯函数的原因：``?tab=rtl&line=82`` 这类锚点的合并/清理规则必须有测试，
 * 而页面组件本身依赖路由与数据加载，不适合做细粒度断言。
 */
export const RUN_TABS = [
  { key: "overview", label: "Overview" },
  { key: "failures", label: "Failures" },
  { key: "stages", label: "Stages" },
  { key: "canvas", label: "Run viewer" },
  { key: "rtl", label: "RTL" },
  { key: "evidence", label: "Evidence" },
  { key: "artifacts", label: "Artifacts" },
  { key: "activity", label: "Activity" },
] as const;

export type RunTabKey = (typeof RUN_TABS)[number]["key"];

export function parseRunTab(raw: string | null): RunTabKey {
  const match = RUN_TABS.find((tab) => tab.key === raw);
  return match ? match.key : "overview";
}

/**
 * 切页签：overview 不写 ``tab``。
 *
 * ``line`` 与页签解耦，不在这里删除：用户从 RTL 切去看证据再切回来，
 * 应当仍落在同一行；其他页签不消费这个参数，留着无害。
 */
export function withTab(
  params: URLSearchParams,
  next: RunTabKey,
): URLSearchParams {
  const merged = new URLSearchParams(params);
  if (next === "overview") {
    merged.delete("tab");
  } else {
    merged.set("tab", next);
  }
  return merged;
}

/** 设置/清除行锚点；不触碰其他参数。 */
export function withLine(params: URLSearchParams, line: number | null): URLSearchParams {
  const merged = new URLSearchParams(params);
  if (line === null) {
    merged.delete("line");
  } else {
    merged.set("line", String(line));
  }
  return merged;
}

/** ``?signal=`` 的长度上限：VCD 层次名再长也不该把整段文本塞进地址栏。 */
export const MAX_SIGNAL_PARAM = 160;

/** VCD 名字允许的字符：字母数字、``_ $ . : [ ] / -``。其余一律视为非法。 */
const SIGNAL_RE = /^[A-Za-z0-9_$.:\[\]/-]+$/;

/**
 * 解析 ``?signal=``：只接受形如 ``fifo.mem[3]`` / ``$rootio.clk`` 的名字。
 *
 * 名字最终只用于在源码里做整词文本匹配，不参与任何执行或路径拼接，
 * 因此这里只做字符集与长度过滤，不做语义校验。
 */
export function parseSignalParam(raw: string | null): string | null {
  if (raw === null) {
    return null;
  }
  const value = raw.trim();
  if (value === "" || value.length > MAX_SIGNAL_PARAM || !SIGNAL_RE.test(value)) {
    return null;
  }
  return value;
}

/** 设置/清除信号联动参数；不触碰页签与行锚点。 */
export function withSignal(params: URLSearchParams, signal: string | null): URLSearchParams {
  const merged = new URLSearchParams(params);
  if (signal === null || signal.trim() === "") {
    merged.delete("signal");
  } else {
    merged.set("signal", signal.trim());
  }
  return merged;
}
