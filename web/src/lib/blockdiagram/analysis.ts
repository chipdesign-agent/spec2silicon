/**
 * 画布本地分析（纯函数）：只把结构事实整理成可定位的行，不产生新的结论。
 *
 * 用途：
 * - 底部 Local Checks：按检查族汇总，区分 passed / warning / error；
 * - AI Assistant 的 “本地事实” 区：位宽表、未连接端口、问题定位；
 * - 所有 finding 都能回指 block / net，点击即选中画布对象。
 *
 * 这里的结论全部来自 lintScope 的 CanvasIssue 与模型字段，不冒充仿真/综合。
 */
import { findPort, listBlocks, listNets } from "./doc";
import type { CanvasDoc, CanvasIssue, IssueCode, IssueSeverity } from "./types";

export interface ScopeStats {
  blocks: number;
  nets: number;
  registers: number;
  memories: number;
  counters: number;
  errors: number;
  warnings: number;
}

export function scopeStats(doc: CanvasDoc, scopeId: string | null, issues: readonly CanvasIssue[]): ScopeStats {
  const blocks = listBlocks(doc, scopeId);
  let errors = 0;
  let warnings = 0;
  for (const issue of issues) {
    if (issue.severity === "error") {
      errors += 1;
    } else if (issue.severity === "warning") {
      warnings += 1;
    }
  }
  return {
    blocks: blocks.length,
    nets: listNets(doc, scopeId).length,
    registers: blocks.filter((block) => block.kind === "register").length,
    memories: blocks.filter((block) => block.kind === "memory" || block.kind === "fifo").length,
    counters: blocks.filter((block) => block.kind === "counter").length,
    errors,
    warnings,
  };
}

const ISSUE_TITLE: Record<IssueCode, string> = {
  "name-empty": "Block name is empty",
  "name-duplicate": "Duplicate block name",
  "net-broken": "Dangling net",
  "net-direction": "Net direction",
  "net-width": "Width mismatch",
  "input-open": "Undriven inputs",
  "output-open": "Unconnected outputs",
  "empty-scope": "Empty scope",
};

export function issueTitle(code: IssueCode): string {
  return ISSUE_TITLE[code];
}

export interface Finding {
  id: string;
  severity: IssueSeverity;
  code: IssueCode;
  title: string;
  detail: string;
  blockId: string | null;
  netId: string | null;
  portId: string | null;
}

export function findingsFromIssues(issues: readonly CanvasIssue[]): Finding[] {
  return issues.map((issue) => ({
    id: issue.id,
    severity: issue.severity,
    code: issue.code,
    title: ISSUE_TITLE[issue.code],
    detail: issue.message,
    blockId: issue.block_id,
    netId: issue.net_id ?? null,
    portId: issue.port_id ?? null,
  }));
}

export interface CheckRow {
  id: string;
  title: string;
  /** 这一族检查的结论；没有发现问题时为 passed。 */
  status: "passed" | "warning" | "error" | "info";
  count: number;
  detail: string;
  codes: IssueCode[];
}

const CHECKS: readonly Omit<CheckRow, "status" | "count">[] = [
  {
    id: "names",
    title: "Block names",
    detail: "Every block in scope has a unique, non-empty name.",
    codes: ["name-empty", "name-duplicate"],
  },
  {
    id: "widths",
    title: "Port widths",
    detail: "Connected ports agree on bit width.",
    codes: ["net-width"],
  },
  {
    id: "direction",
    title: "Net directions",
    detail: "Every net runs from an output to an input.",
    codes: ["net-direction", "net-broken"],
  },
  {
    id: "connectivity",
    title: "Connectivity",
    detail: "Inputs are driven and outputs are consumed.",
    codes: ["input-open", "output-open"],
  },
];

function worst(severities: readonly IssueSeverity[]): CheckRow["status"] {
  if (severities.includes("error")) {
    return "error";
  }
  if (severities.includes("warning")) {
    return "warning";
  }
  return "passed";
}

/** 固定的四族检查；每组都返回，没有问题的也返回 passed，便于看检查范围。 */
export function checkSummary(issues: readonly CanvasIssue[]): CheckRow[] {
  const rows: CheckRow[] = CHECKS.map((check) => {
    const hits = issues.filter((issue) => check.codes.includes(issue.code));
    return {
      ...check,
      status: worst(hits.map((issue) => issue.severity)),
      count: hits.length,
    };
  });
  const empty = issues.filter((issue) => issue.code === "empty-scope");
  if (empty.length > 0) {
    rows.push({
      id: "scope",
      title: "Scope content",
      detail: "The current scope contains at least one block.",
      status: "info",
      count: empty.length,
      codes: ["empty-scope"],
    });
  }
  return rows;
}

export interface PortFact {
  blockId: string;
  blockName: string;
  portId: string;
  portName: string;
  direction: "input" | "output";
  width: number;
  connected: boolean;
}

/** 当前 scope 所有端口的位宽与连接状态；用于位宽表与“未连接端口”统计。 */
export function portFacts(doc: CanvasDoc, scopeId: string | null): PortFact[] {
  const connected = new Set<string>();
  for (const net of listNets(doc, scopeId)) {
    connected.add(`${net.from.block}:${net.from.port}`);
    connected.add(`${net.to.block}:${net.to.port}`);
  }
  const facts: PortFact[] = [];
  for (const block of listBlocks(doc, scopeId)) {
    for (const port of block.ports) {
      facts.push({
        blockId: block.id,
        blockName: block.name,
        portId: port.id,
        portName: port.name,
        direction: port.direction,
        width: port.width,
        connected: connected.has(`${block.id}:${port.id}`),
      });
    }
  }
  return facts;
}

export interface WidthRow {
  name: string;
  widths: number[];
  /** 同名端口在不同块上位宽不一致时置 true（仅提示，不替代 net-width 检查）。 */
  conflict: boolean;
}

/** 同名端口的位宽汇总；写清来源块，避免只给一个无法定位的数字。 */
export function widthTable(facts: readonly PortFact[], limit = 12): WidthRow[] {
  const byName = new Map<string, { widths: Set<number>; sources: string[] }>();
  for (const fact of facts) {
    const entry = byName.get(fact.portName) ?? { widths: new Set<number>(), sources: [] };
    entry.widths.add(fact.width);
    entry.sources.push(`${fact.blockName}.${fact.portName}`);
    byName.set(fact.portName, entry);
  }
  return [...byName.entries()]
    .map(([name, entry]) => ({
      name,
      widths: [...entry.widths].sort((a, b) => a - b),
      conflict: entry.widths.size > 1,
    }))
    .sort((left, right) => left.name.localeCompare(right.name))
    .slice(0, limit);
}

/** 未连接端口：按块聚合成一行，点击定位到块。 */
export interface UnconnectedBlock {
  blockId: string;
  blockName: string;
  ports: string[];
}

export function unconnectedPorts(facts: readonly PortFact[]): UnconnectedBlock[] {
  const map = new Map<string, UnconnectedBlock>();
  for (const fact of facts) {
    if (fact.connected) {
      continue;
    }
    const entry = map.get(fact.blockId) ?? {
      blockId: fact.blockId,
      blockName: fact.blockName,
      ports: [],
    };
    entry.ports.push(fact.portName);
    map.set(fact.blockId, entry);
  }
  return [...map.values()].sort((left, right) => left.blockName.localeCompare(right.blockName));
}

/** 某个端口两端是否在位宽上对齐；Net 检查器与工具提示共用。 */
export function netWidths(
  doc: CanvasDoc,
  net: { from: { block: string; port: string }; to: { block: string; port: string } },
): { from: number; to: number; mismatch: boolean } | null {
  const fromBlock = doc.blocks[net.from.block];
  const toBlock = doc.blocks[net.to.block];
  if (fromBlock === undefined || toBlock === undefined) {
    return null;
  }
  const from = findPort(fromBlock, net.from.port);
  const to = findPort(toBlock, net.to.port);
  if (from === null || to === null) {
    return null;
  }
  return { from: from.width, to: to.width, mismatch: from.width !== to.width };
}
