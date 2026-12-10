/**
 * ORFS 后端运行（`/api/v3/implementation/orfs-runs`）的前端契约层。
 *
 * 后端 `report` 声明为 `dict[str, Any] | None`：它是 ORFS 生成的 `6_report.json`
 * 解析结果原样透传，没有 response_model 兜底。所以这一层必须做运行时核对——
 * 字段缺失、类型不符、非有限数一律判为无效并抛错，绝不用 0 或估算值补位
 * （AGENTS.md 红线 8：PPA 数字只能来自工具生成的报告）。
 */
import { isRecord } from "./shared";

export type OrfsRunStatus = "pending" | "running" | "succeeded" | "failed";

const ORFS_STATUSES: readonly OrfsRunStatus[] = ["pending", "running", "succeeded", "failed"];

/** 非终态：需要继续轮询。终态由后端写行，客户端不再猜。 */
export const ORFS_ACTIVE_STATUSES: ReadonlySet<OrfsRunStatus> = new Set(["pending", "running"]);

/** 报告里缺键时的显示值；不能写成 0，那会被读成实测结果。 */
export const ORFS_MISSING = "—";

/** 与后端 ``OrfsPPA`` 逐字段对应；全部可空，ORFS 未产出的键保持 null。 */
export interface OrfsPpaView {
  instance_area_um2: number | null;
  core_area_um2: number | null;
  die_area_um2: number | null;
  utilization: number | null;
  instance_count: number | null;
  stdcell_count: number | null;
  sequential_count: number | null;
  setup_ws_ns: number | null;
  setup_tns_ns: number | null;
  hold_ws_ns: number | null;
  hold_tns_ns: number | null;
  fmax_hz: number | null;
  power_total_w: number | null;
  power_internal_w: number | null;
  power_switching_w: number | null;
  power_leakage_w: number | null;
  setup_violation_count: number | null;
  hold_violation_count: number | null;
  flow_error_count: number | null;
  flow_warning_count: number | null;
}

export interface OrfsReportView {
  status: string;
  run_id: string;
  platform: string;
  design: string;
  isolation: string;
  reason: string;
  /** 恒为 false；这里仍按值读取，前端不把缺省当成已签核。 */
  signoff: boolean;
  simulationPass: boolean;
  ppa: OrfsPpaView | null;
  routeDrcViolations: number | null;
  timingScope: string;
  drcScope: string;
  /** 归档产物条数：只报数量，正文下载走 ArtifactRef，不在前端展开。 */
  artifactCount: number;
}

export interface OrfsRunView {
  runId: string;
  status: OrfsRunStatus;
  designId: string;
  revisionId: string;
  topModule: string;
  platform: string;
  requestedBy: string;
  reason: string;
  createdAt: string | null;
  startedAt: string | null;
  finishedAt: string | null;
  report: OrfsReportView | null;
}

/** 提交体：scope 由客户端补齐，其余与后端 ``OrfsRunRequest`` 对齐。 */
export interface OrfsRunSubmitBody {
  design_id: string;
  revision_id: string;
  top: string;
  rtl_source: string;
  platform: string;
  clock_port: string;
  clock_period_ns: number;
  core_utilization: number;
}

function invalid(detail: string): never {
  throw new Error(`Invalid ORFS payload: ${detail}`);
}

function stringField(record: Record<string, unknown>, key: string): string {
  const value = record[key];
  if (typeof value !== "string") return invalid(`${key} is not a string`);
  return value;
}

function optionalStringField(record: Record<string, unknown>, key: string): string | null {
  const value = record[key];
  if (value === null || value === undefined) return null;
  if (typeof value !== "string") return invalid(`${key} is not a string`);
  return value;
}

/** 只接受有限数：NaN / Infinity / 字符串数字都视为报告被篡改或版本不匹配。 */
function numberField(record: Record<string, unknown>, key: string): number | null {
  const value = record[key];
  if (value === null || value === undefined) return null;
  if (typeof value !== "number" || !Number.isFinite(value)) return invalid(`${key} is not finite`);
  return value;
}

function booleanField(record: Record<string, unknown>, key: string): boolean {
  const value = record[key];
  if (value === undefined) return false;
  if (typeof value !== "boolean") return invalid(`${key} is not a boolean`);
  return value;
}

/** ppa 整块缺失时的空位：与「ppa 存在但某键缺失」在展示上都是「—」，但语义上能区分。 */
const EMPTY_PPA: OrfsPpaView = {
  instance_area_um2: null, core_area_um2: null, die_area_um2: null, utilization: null,
  instance_count: null, stdcell_count: null, sequential_count: null,
  setup_ws_ns: null, setup_tns_ns: null, hold_ws_ns: null, hold_tns_ns: null, fmax_hz: null,
  power_total_w: null, power_internal_w: null, power_switching_w: null, power_leakage_w: null,
  setup_violation_count: null, hold_violation_count: null,
  flow_error_count: null, flow_warning_count: null,
};

function parsePpa(value: unknown): OrfsPpaView | null {
  if (value === null || value === undefined) return null;
  if (!isRecord(value)) return invalid("ppa is not an object");
  return {
    instance_area_um2: numberField(value, "instance_area_um2"),
    core_area_um2: numberField(value, "core_area_um2"),
    die_area_um2: numberField(value, "die_area_um2"),
    utilization: numberField(value, "utilization"),
    instance_count: numberField(value, "instance_count"),
    stdcell_count: numberField(value, "stdcell_count"),
    sequential_count: numberField(value, "sequential_count"),
    setup_ws_ns: numberField(value, "setup_ws_ns"),
    setup_tns_ns: numberField(value, "setup_tns_ns"),
    hold_ws_ns: numberField(value, "hold_ws_ns"),
    hold_tns_ns: numberField(value, "hold_tns_ns"),
    fmax_hz: numberField(value, "fmax_hz"),
    power_total_w: numberField(value, "power_total_w"),
    power_internal_w: numberField(value, "power_internal_w"),
    power_switching_w: numberField(value, "power_switching_w"),
    power_leakage_w: numberField(value, "power_leakage_w"),
    setup_violation_count: numberField(value, "setup_violation_count"),
    hold_violation_count: numberField(value, "hold_violation_count"),
    flow_error_count: numberField(value, "flow_error_count"),
    flow_warning_count: numberField(value, "flow_warning_count"),
  };
}

export function parseOrfsReport(value: unknown): OrfsReportView | null {
  // 未跑完 / 工具未产出报告时后端给 null：这是"还没有数字"，不是"数字为 0"。
  if (value === null || value === undefined) return null;
  if (!isRecord(value)) return invalid("report is not an object");
  const artifacts = isRecord(value["artifacts"]) ? Object.keys(value["artifacts"]).length : 0;
  return {
    status: stringField(value, "status"),
    run_id: stringField(value, "run_id"),
    platform: stringField(value, "platform"),
    design: stringField(value, "design"),
    isolation: stringField(value, "isolation"),
    reason: stringField(value, "reason"),
    signoff: booleanField(value, "signoff"),
    simulationPass: booleanField(value, "simulation_pass"),
    ppa: parsePpa(value["ppa"]),
    routeDrcViolations: numberField(value, "route_drc_violations"),
    timingScope: stringField(value, "timing_scope"),
    drcScope: stringField(value, "drc_scope"),
    artifactCount: artifacts,
  };
}

export function parseOrfsRun(value: unknown): OrfsRunView {
  if (!isRecord(value)) return invalid("run is not an object");
  const status = stringField(value, "status");
  if (!ORFS_STATUSES.includes(status as OrfsRunStatus)) return invalid(`unknown status ${status}`);
  return {
    runId: stringField(value, "run_id"),
    status: status as OrfsRunStatus,
    designId: stringField(value, "design_id"),
    revisionId: stringField(value, "revision_id"),
    topModule: stringField(value, "top_module"),
    platform: stringField(value, "platform"),
    requestedBy: stringField(value, "requested_by"),
    reason: stringField(value, "reason"),
    createdAt: optionalStringField(value, "created_at"),
    startedAt: optionalStringField(value, "started_at"),
    finishedAt: optionalStringField(value, "finished_at"),
    report: parseOrfsReport(value["report"]),
  };
}

export function parseOrfsRunList(value: unknown): OrfsRunView[] {
  if (!isRecord(value) || !Array.isArray(value["runs"])) return invalid("list is missing runs");
  return value["runs"].map(parseOrfsRun);
}

export function isOrfsActive(status: OrfsRunStatus): boolean {
  return ORFS_ACTIVE_STATUSES.has(status);
}

/** 去掉 toFixed 补出来的尾零；"100" 这类整串不能被误裁成 "1"。 */
function trimZero(value: string): string {
  return value.includes(".") ? value.replace(/0+$/, "").replace(/\.$/, "") : value;
}

function fixed(value: number, digits: number): string {
  return trimZero(value.toFixed(digits));
}

/** 报告数值 → 展示串。null 一律 ORFS_MISSING，不做任何补位。 */
export function orfsNumber(value: number | null, digits = 2): string {
  return value === null ? ORFS_MISSING : fixed(value, digits);
}

/** 带换算的展示：换算系数只用于单位（Hz→MHz、W→mW、比例→百分比）。 */
export function orfsScaled(value: number | null, factor: number, digits = 2): string {
  return value === null ? ORFS_MISSING : fixed(value * factor, digits);
}

export type OrfsMetricGroup = "area" | "cells" | "timing" | "power" | "checks";

export interface OrfsMetricRow {
  group: OrfsMetricGroup;
  label: string;
  value: string;
}

/**
 * PPA 表格行。顺序即展示顺序；缺键的行仍然出现，值为 ``ORFS_MISSING``，
 * 这样"工具没给数"和"给了 0"在界面上是两种能区分的状态。
 */
export function orfsMetricRows(report: OrfsReportView | null): OrfsMetricRow[] {
  if (report === null) return [];
  const ppa = report.ppa ?? EMPTY_PPA;
  return [
    { group: "area", label: "Instance area", value: `${orfsNumber(ppa.instance_area_um2, 2)} um²` },
    { group: "area", label: "Core area", value: `${orfsNumber(ppa.core_area_um2, 2)} um²` },
    { group: "area", label: "Die area", value: `${orfsNumber(ppa.die_area_um2, 2)} um²` },
    { group: "area", label: "Utilization", value: orfsScaled(ppa.utilization, 100, 2) },
    { group: "cells", label: "Std cells", value: orfsNumber(ppa.stdcell_count, 0) },
    { group: "cells", label: "Instances (incl. filler)", value: orfsNumber(ppa.instance_count, 0) },
    { group: "cells", label: "Sequential cells", value: orfsNumber(ppa.sequential_count, 0) },
    { group: "timing", label: "Setup WS", value: `${orfsNumber(ppa.setup_ws_ns, 4)} ns` },
    { group: "timing", label: "Setup TNS", value: `${orfsNumber(ppa.setup_tns_ns, 4)} ns` },
    { group: "timing", label: "Hold WS", value: `${orfsNumber(ppa.hold_ws_ns, 4)} ns` },
    { group: "timing", label: "Hold TNS", value: `${orfsNumber(ppa.hold_tns_ns, 4)} ns` },
    { group: "timing", label: "fmax", value: `${orfsScaled(ppa.fmax_hz, 1e-6, 3)} MHz` },
    { group: "power", label: "Total power", value: `${orfsScaled(ppa.power_total_w, 1e3, 4)} mW` },
    { group: "power", label: "Internal", value: `${orfsScaled(ppa.power_internal_w, 1e3, 4)} mW` },
    { group: "power", label: "Switching", value: `${orfsScaled(ppa.power_switching_w, 1e3, 4)} mW` },
    { group: "power", label: "Leakage", value: `${orfsScaled(ppa.power_leakage_w, 1e3, 4)} mW` },
    { group: "checks", label: "Route DRC violations", value: orfsNumber(report.routeDrcViolations, 0) },
    { group: "checks", label: "Setup violations", value: orfsNumber(ppa.setup_violation_count, 0) },
    { group: "checks", label: "Hold violations", value: orfsNumber(ppa.hold_violation_count, 0) },
    { group: "checks", label: "Flow errors", value: orfsNumber(ppa.flow_error_count, 0) },
    { group: "checks", label: "Flow warnings", value: orfsNumber(ppa.flow_warning_count, 0) },
  ];
}

export const ORFS_METRIC_GROUPS: readonly { id: OrfsMetricGroup; label: string }[] = [
  { id: "area", label: "Area" },
  { id: "cells", label: "Cell count" },
  { id: "timing", label: "Timing" },
  { id: "power", label: "Power" },
  { id: "checks", label: "DRC / DRV / Flow" },
];
