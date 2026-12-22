/**
 * 实现流（`/api/v3/implementation/flows`）与执行环境（`…/environments`）的前端契约层。
 *
 * 为什么需要单独一层而不是页面里 `fetch` 完直接 `.map()`：
 * - `environments` 端点后端返回的是裸 `dict`，没有 response_model 兜底；
 * - 页面曾经在本模块缺席时**回退到四条硬编码 Flow**，其中 Vivado / Synopsys
 *   在本部署里根本没装——那等于界面上摆了不能用的按钮（AGENTS.md 红线 3、8）。
 *   现在这里只做一件事：后端登记了什么就呈现什么；字段不齐就抛错，
 *   由页面把错误显示出来，绝不静默补一份"看起来对"的清单。
 */
import { isRecord } from "./shared";

export interface ImplementationStageView {
  stage_id: string;
  kind: string;
  tool_category: string | null;
  tool_target: string | null;
  description: string;
}

export interface ImplementationFlowView {
  flow_id: string;
  display_name: string;
  /** 后端 `FlowDomain.value`；未知值原样保留，不折进 fpga/asic 两类。 */
  domain: string;
  version: number;
  description: string;
  stages: ImplementationStageView[];
}

export interface ImplementationFlowListView {
  flows: ImplementationFlowView[];
  total: number;
  /** 后端是否把这份清单当作已登记事实；无注册表时仍可读，但要标明来源。 */
  source: string;
}

export interface ImplementationToolView {
  name: string;
  version: string;
}

export interface ImplementationEnvironmentView {
  environment_id: string;
  name: string;
  description: string;
  runtime_type: string;
  tools: ImplementationToolView[];
  capability_bindings: string[];
  status: string;
}

export interface ImplementationEnvironmentListView {
  environments: ImplementationEnvironmentView[];
  total: number;
  source: string;
}

function invalid(detail: string): never {
  throw new Error(`Invalid implementation payload: ${detail}`);
}

function stringField(record: Record<string, unknown>, key: string): string {
  const value = record[key];
  if (typeof value !== "string") return invalid(`${key} is not a string`);
  return value;
}

function numberField(record: Record<string, unknown>, key: string): number {
  const value = record[key];
  if (typeof value !== "number" || !Number.isFinite(value)) return invalid(`${key} is not a finite number`);
  return value;
}

function optionalStringField(record: Record<string, unknown>, key: string): string | null {
  const value = record[key];
  if (value === null || value === undefined) return null;
  if (typeof value !== "string") return invalid(`${key} is not a string`);
  return value;
}

function stringList(record: Record<string, unknown>, key: string): string[] {
  const value = record[key];
  if (value === null || value === undefined) return [];
  if (!Array.isArray(value) || value.some((item) => typeof item !== "string")) {
    return invalid(`${key} is not a list of strings`);
  }
  return value as string[];
}

function parseStage(value: unknown): ImplementationStageView {
  if (!isRecord(value)) return invalid("stage is not an object");
  return {
    stage_id: stringField(value, "stage_id"),
    kind: stringField(value, "kind"),
    tool_category: optionalStringField(value, "tool_category"),
    tool_target: optionalStringField(value, "tool_target"),
    description: optionalStringField(value, "description") ?? "",
  };
}

function parseFlow(value: unknown): ImplementationFlowView {
  if (!isRecord(value)) return invalid("flow is not an object");
  const stages = value["stages"];
  if (!Array.isArray(stages)) return invalid("flow is missing stages");
  return {
    flow_id: stringField(value, "flow_id"),
    display_name: stringField(value, "display_name"),
    domain: stringField(value, "domain"),
    version: numberField(value, "version"),
    description: optionalStringField(value, "description") ?? "",
    stages: stages.map(parseStage),
  };
}

export function parseImplementationFlows(value: unknown): ImplementationFlowListView {
  if (!isRecord(value) || !Array.isArray(value["flows"])) return invalid("response is missing flows");
  return {
    flows: value["flows"].map(parseFlow),
    total: numberField(value, "total"),
    source: optionalStringField(value, "source") ?? "builtin_registry",
  };
}

function parseTool(value: unknown): ImplementationToolView {
  if (!isRecord(value)) return invalid("tool is not an object");
  return {
    name: stringField(value, "name"),
    version: optionalStringField(value, "version") ?? "",
  };
}

function parseEnvironment(value: unknown): ImplementationEnvironmentView {
  if (!isRecord(value)) return invalid("environment is not an object");
  const toolchain = value["toolchain"];
  // 后端 toolchain 是个对象（含 tools 列表）；缺整块时按"没有登记工具"处理，不编。
  const tools = isRecord(toolchain) && Array.isArray(toolchain["tools"])
    ? (toolchain["tools"] as unknown[]).map(parseTool)
    : [];
  return {
    environment_id: stringField(value, "environment_id"),
    name: stringField(value, "name"),
    description: optionalStringField(value, "description") ?? "",
    runtime_type: optionalStringField(value, "runtime_type") ?? "",
    tools,
    capability_bindings: stringList(value, "capability_bindings"),
    status: optionalStringField(value, "status") ?? "",
  };
}

export function parseImplementationEnvironments(value: unknown): ImplementationEnvironmentListView {
  if (!isRecord(value) || !Array.isArray(value["environments"])) return invalid("response is missing environments");
  const environments = value["environments"].map(parseEnvironment);
  const declaredTotal = typeof value["total"] === "number" ? (value["total"] as number) : environments.length;
  return {
    environments,
    total: declaredTotal,
    source: optionalStringField(value, "source") ?? "unknown",
  };
}

/** 过滤按钮的域列表来自实际返回的 flow，不预设"只有 FPGA / ASIC 两类"。 */
export function domainsPresent(flows: readonly ImplementationFlowView[]): string[] {
  const seen = new Set<string>();
  for (const flow of flows) seen.add(flow.domain);
  return [...seen].sort();
}
