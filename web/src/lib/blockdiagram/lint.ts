/**
 * 本地校验：只报"图上可判定"的事实（重名、方向、位宽、未驱动）。
 *
 * 不检查时序、复位优先级或功能正确性——那些必须来自仿真或人工评审。
 * "无驱动 / 未连接"按块聚合成一条（带端口名列表），避免 20 条警告刷屏。
 *
 * Web Worker 预留：`ValidationService.validate` 是全量输入的纯函数，
 * 后续可以把同一实现搬进 worker，主线程只换成一个 postMessage 适配器
 * （输入 CanvasDoc，输出 CanvasIssue[]，两者都可结构化克隆）。
 */
import { findPort, listBlocks, listNets } from "./doc";
import type {
  CanvasDoc,
  CanvasIssue,
  IssueCounts,
  IssueSeverity,
} from "./types";

export interface ValidationService {
  readonly kind: "sync";
  validate(doc: CanvasDoc): CanvasIssue[];
}

function severityRank(severity: IssueSeverity): number {
  return severity === "error" ? 0 : severity === "warning" ? 1 : 2;
}

function portKey(blockId: string, portId: string): string {
  return `${blockId}:${portId}`;
}

function describeInputs(blockName: string, names: readonly string[]): string {
  if (names.length === 1) {
    return `${blockName}: input "${names[0]}" has no driver.`;
  }
  return `${blockName}: ${names.length} inputs have no driver (${names.join(", ")}).`;
}

function describeOutputs(blockName: string, names: readonly string[]): string {
  if (names.length === 1) {
    return `${blockName}: output "${names[0]}" is not connected.`;
  }
  return `${blockName}: ${names.length} outputs are not connected (${names.join(", ")}).`;
}

function describeNet(from: string, to: string): string {
  return `${from} → ${to}`;
}

export function lintScope(doc: CanvasDoc, scopeId: string | null): CanvasIssue[] {
  const blocks = listBlocks(doc, scopeId);
  const nets = listNets(doc, scopeId);
  const issues: CanvasIssue[] = [];

  const seenNames = new Map<string, string>();
  for (const block of blocks) {
    const key = block.name.trim().toLowerCase();
    if (key === "") {
      issues.push({
        id: `name-empty:${scopeId ?? "root"}:${block.id}`,
        severity: "error",
        code: "name-empty",
        message: `A ${block.kind} block has an empty name.`,
        scope_id: scopeId,
        block_id: block.id,
      });
      continue;
    }
    const duplicate = seenNames.get(key);
    if (duplicate !== undefined) {
      issues.push({
        id: `name-dup:${scopeId ?? "root"}:${block.id}`,
        severity: "error",
        code: "name-duplicate",
        message: `Duplicate block name "${block.name}" (also used by ${duplicate}).`,
        scope_id: scopeId,
        block_id: block.id,
      });
    } else {
      seenNames.set(key, block.id);
    }
  }

  const driven = new Set<string>();
  const consumed = new Set<string>();
  for (const net of nets) {
    const source = doc.blocks[net.from.block];
    const target = doc.blocks[net.to.block];
    const sourcePort = source === undefined ? null : findPort(source, net.from.port);
    const targetPort = target === undefined ? null : findPort(target, net.to.port);
    if (source === undefined || target === undefined || sourcePort === null || targetPort === null) {
      issues.push({
        id: `net-broken:${net.id}`,
        severity: "error",
        code: "net-broken",
        message: `Net ${describeNet(
          `${net.from.block}.${net.from.port}`,
          `${net.to.block}.${net.to.port}`,
        )} points at a port that no longer exists.`,
        scope_id: scopeId,
        block_id: null,
        net_id: net.id,
      });
      continue;
    }
    if (sourcePort.direction !== "output" || targetPort.direction !== "input") {
      issues.push({
        id: `net-direction:${net.id}`,
        severity: "error",
        code: "net-direction",
        message: `Net ${describeNet(
          `${source.name}.${sourcePort.name}`,
          `${target.name}.${targetPort.name}`,
        )} must go from an output to an input.`,
        scope_id: scopeId,
        block_id: target.id,
        net_id: net.id,
      });
      continue;
    }
    driven.add(portKey(target.id, targetPort.id));
    consumed.add(portKey(source.id, sourcePort.id));
    if (sourcePort.width !== targetPort.width) {
      issues.push({
        id: `net-width:${net.id}`,
        severity: "error",
        code: "net-width",
        message:
          `Width mismatch on ${describeNet(
            `${source.name}.${sourcePort.name}[${sourcePort.width}]`,
            `${target.name}.${targetPort.name}[${targetPort.width}]`,
          )}.`,
        scope_id: scopeId,
        block_id: target.id,
        port_id: targetPort.id,
        net_id: net.id,
      });
    }
  }

  for (const block of blocks) {
    // io 块本身就是边界；owner 块在子图里是边界引脚，不参与"未驱动"统计。
    if (block.kind === "io" || block.id === scopeId) {
      continue;
    }
    const openInputs = block.ports.filter(
      (port) => port.direction === "input" && !driven.has(portKey(block.id, port.id)),
    );
    if (openInputs.length > 0) {
      const names = openInputs.map((port) => port.name);
      issues.push({
        id: `input-open:${block.id}`,
        severity: "warning",
        code: "input-open",
        message: describeInputs(block.name, names),
        scope_id: scopeId,
        block_id: block.id,
        ports: names,
      });
    }
    const openOutputs = block.ports.filter(
      (port) => port.direction === "output" && !consumed.has(portKey(block.id, port.id)),
    );
    if (openOutputs.length > 0) {
      const names = openOutputs.map((port) => port.name);
      issues.push({
        id: `output-open:${block.id}`,
        severity: "warning",
        code: "output-open",
        message: describeOutputs(block.name, names),
        scope_id: scopeId,
        block_id: block.id,
        ports: names,
      });
    }
  }

  if (blocks.length === 0) {
    issues.push({
      id: `empty:${scopeId ?? "root"}`,
      severity: "info",
      code: "empty-scope",
      message: scopeId === null
        ? "This diagram is empty. Add blocks from the library, then drag between ports to wire them."
        : "This subgraph is empty. Add blocks to describe what the parent block contains.",
      scope_id: scopeId,
      block_id: null,
    });
  }

  return issues;
}

/** 所有 scope 全量校验；跨层问题也能在问题面板里定位。 */
export function lintDoc(doc: CanvasDoc): CanvasIssue[] {
  const scopes: Array<string | null> = [null];
  for (const block of Object.values(doc.blocks)) {
    if (block.kind !== "io") {
      scopes.push(block.id);
    }
  }
  const issues: CanvasIssue[] = [];
  for (const scopeId of scopes) {
    const scopeIssues = lintScope(doc, scopeId);
    if (scopeIssues.length === 0) {
      continue;
    }
    if (scopeIssues.length === 1 && scopeIssues[0]?.code === "empty-scope" && scopeId !== null) {
      continue;
    }
    issues.push(...scopeIssues);
  }
  return issues.sort((left, right) => severityRank(left.severity) - severityRank(right.severity));
}

export function countIssues(issues: readonly CanvasIssue[]): IssueCounts {
  let errors = 0;
  let warnings = 0;
  let infos = 0;
  for (const issue of issues) {
    if (issue.severity === "error") {
      errors += 1;
    } else if (issue.severity === "warning") {
      warnings += 1;
    } else {
      infos += 1;
    }
  }
  return { errors, warnings, infos };
}

export interface IssueGroup {
  key: string;
  scope_id: string | null;
  block_id: string | null;
  title: string;
  severity: IssueSeverity;
  issues: CanvasIssue[];
}

/** 问题面板按块分组；块外问题（断线、空图）归到 scope 分组。 */
export function groupIssues(doc: CanvasDoc, issues: readonly CanvasIssue[]): IssueGroup[] {
  const groups = new Map<string, IssueGroup>();
  for (const issue of issues) {
    const key = `${issue.scope_id ?? "root"}:${issue.block_id ?? "diagram"}`;
    let group = groups.get(key);
    if (group === undefined) {
      const block = issue.block_id === null ? undefined : doc.blocks[issue.block_id];
      const scopeBlock = issue.scope_id === null ? undefined : doc.blocks[issue.scope_id];
      const title = block?.name
        ?? (scopeBlock === undefined ? "Diagram" : `${scopeBlock.name} (subgraph)`);
      group = {
        key,
        scope_id: issue.scope_id,
        block_id: issue.block_id,
        title,
        severity: issue.severity,
        issues: [],
      };
      groups.set(key, group);
    }
    group.issues.push(issue);
    if (severityRank(issue.severity) < severityRank(group.severity)) {
      group.severity = issue.severity;
    }
  }
  return [...groups.values()].sort((left, right) => {
    const bySeverity = severityRank(left.severity) - severityRank(right.severity);
    return bySeverity !== 0 ? bySeverity : left.title.localeCompare(right.title);
  });
}

export const syncValidation: ValidationService = {
  kind: "sync",
  validate: lintDoc,
};
