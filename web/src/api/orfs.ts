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

/**
 * 归档产物引用（后端 `OrfsReport.artifacts` 的 value 是 `ArtifactRef`）。
 *
 * 除字典键以外全部按**可空**读取：`ArtifactRef` 本身保证这些字段齐全，但历史
 * 归档与旧版报告可能只落了 checksum。这里宁可显示「未知」，也不能把缺失字段
 * 渲染成 0 或空串——那会被读成「这个 GDS 是空的」。
 */
export interface OrfsArtifactView {
  /** 归档键，如 `6_final.gds`、`5_route_drc.rpt`；由后端字典键给出。 */
  name: string;
  checksum: string | null;
  filename: string | null;
  version: number | null;
  size_bytes: number | null;
  media_type: string | null;
  kind: string | null;
}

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
  /** 归档产物条数（= `artifacts.length`，保留是为了不改既有面板的读数）。 */
  artifactCount: number;
  /** 归档产物名单（真实字典键）；物理设计视图只消费这份名单，不猜文件名。 */
  artifacts: OrfsArtifactView[];
}

export interface OrfsRunView {
  configuration?: OrfsRunConfiguration;
  change?: import("./physicalRisk").PhysicalChange;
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

export interface OrfsRunConfiguration {
  flowId: string;
  flowVersion: number | null;
  rtlPath: string | null;
  clockPort: string | null;
  clockPeriodNs: number | null;
  coreUtilization: number | null;
}

export interface ImplementationRunSetup {
  flow_id: string;
  version: number | null;
  source: "project" | "compatibility";
  form: "orfs" | null;
  available: boolean;
}

/** 提交体：scope 由客户端补齐，其余与后端 ``OrfsRunRequest`` 对齐。 */
export interface OrfsRunSubmitBody {
  flow_version?: number;
  change?: {confirmed: true; proposal: import("./physicalRisk").PhysicalChange};
  design_id: string;
  revision_id: string;
  rtl_path: string;
  top: string;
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

/** 可选数：与 `numberField` 的区别是缺键合法（旧归档没带这个字段），但给了就必须是有限数。 */
function optionalNumberField(record: Record<string, unknown>, key: string): number | null {
  const value = record[key];
  if (value === null || value === undefined) return null;
  if (typeof value !== "number" || !Number.isFinite(value)) return invalid(`${key} is not finite`);
  return value;
}

/**
 * 归档产物名单。键名是后端 `OrfsReport.artifacts` 的字典键，直接来自 ORFS 输出文件；
 * value 不是对象时判为契约不符——那说明归档结构变了，此时列不出可信名单。
 */
export function parseOrfsArtifacts(value: unknown): OrfsArtifactView[] {
  if (value === null || value === undefined) return [];
  if (!isRecord(value)) return invalid("artifacts is not an object");
  return Object.entries(value).map(([name, entry]) => {
    if (!isRecord(entry)) return invalid(`artifact ${name} is not an object`);
    return {
      name,
      checksum: optionalStringField(entry, "checksum"),
      filename: optionalStringField(entry, "filename"),
      version: optionalNumberField(entry, "version"),
      size_bytes: optionalNumberField(entry, "size_bytes"),
      media_type: optionalStringField(entry, "media_type"),
      kind: optionalStringField(entry, "kind"),
    };
  });
}

export function parseOrfsReport(value: unknown): OrfsReportView | null {
  // 未跑完 / 工具未产出报告时后端给 null：这是"还没有数字"，不是"数字为 0"。
  if (value === null || value === undefined) return null;
  if (!isRecord(value)) return invalid("report is not an object");
  const artifacts = parseOrfsArtifacts(value["artifacts"]);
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
    artifactCount: artifacts.length,
    artifacts,
  };
}

function parseChange(change: unknown): NonNullable<OrfsRunView["change"]> {
  if (!isRecord(change)) return invalid("invalid change");
  const settings = (s: unknown) => {
    if (!isRecord(s) || typeof s.clock_period_ns !== "number" || typeof s.core_utilization !== "number")
      return invalid("invalid trial settings");
    return {clock_period_ns:s.clock_period_ns, core_utilization:s.core_utilization};
  };
  let region = null;
  if (change.region != null) {
    const r=change.region;
    if (!isRecord(r) || !isRecord(r.bbox_dbu) || typeof r.um_per_dbu !== "number" || !(r.um_per_dbu>0))
      return invalid("invalid region");
    const {minX,minY,maxX,maxY}=r.bbox_dbu;
    if (typeof minX!=="number" || typeof minY!=="number" || typeof maxX!=="number" || typeof maxY!=="number"
        || minX>=maxX || minY>=maxY) return invalid("invalid region bounds");
    region={bbox_dbu:{minX,minY,maxX,maxY},um_per_dbu:r.um_per_dbu,def_checksum:stringField(r,"def_checksum")};
  }
  const op = change.placement;
  let placement: import('./physicalRisk').Placement | undefined;
  if (op != null) {
    if (!region || !isRecord(op)) return invalid('invalid placement');
    if (op.kind === 'blockage') placement = {kind: op.kind};
    else if (op.kind === 'padding' && typeof op.sites === 'number' && Number.isInteger(op.sites) && op.sites >= 1 && op.sites <= 8)
      placement = {kind: op.kind, sites: op.sites};
    else if ((op.kind === 'move' || op.kind === 'macro') && typeof op.x_um === 'number' && typeof op.y_um === 'number')
      placement = {kind: op.kind, instance: stringField(op,'instance'), x_um: op.x_um, y_um: op.y_um};
    else return invalid('invalid placement operation');
  }
  return {
    ...(placement ? {placement} : {}),
    baseline_run_id:stringField(change,"baseline_run_id"), design_id:stringField(change,"design_id"),
    revision_id:stringField(change,"revision_id"), rtl_path:stringField(change,"rtl_path"),
    platform:stringField(change,"platform"), top:stringField(change,"top"), clock_port:stringField(change,"clock_port"),
    region, before:settings(change.before), after:settings(change.after),
  };
}

export function parseOrfsRun(value: unknown): OrfsRunView {
  if (!isRecord(value)) return invalid("run is not an object");
  const status = stringField(value, "status");
  if (!ORFS_STATUSES.includes(status as OrfsRunStatus)) return invalid(`unknown status ${status}`);
  const config = value.configuration;
  if (config != null && !isRecord(config)) return invalid("configuration is not an object");
  return {
    runId: stringField(value, "run_id"),
    status: status as OrfsRunStatus,
    ...(value.change ? {change: parseChange(value.change)} : {}),
    ...(config ? { configuration: {
      flowId: stringField(config, "flow_id"),
      flowVersion: optionalNumberField(config, "flow_version"),
      rtlPath: optionalStringField(config, "rtl_path"),
      clockPort: optionalStringField(config, "clock_port"),
      clockPeriodNs: optionalNumberField(config, "clock_period_ns"),
      coreUtilization: optionalNumberField(config, "core_utilization"),
    } } : {}),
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

/**
 * 物理设计视图的产物角色。
 *
 * 判定只看后端给出的真实归档键，不看前端预设：`layout` 是版图正文（GDS/DEF/ODB），
 * 只有拿到这类正文，2D/3D 视图才有可画的东西；`unavailable` 表示这个文件不在名单里。
 * 这里绝不因为"ORFS 一般会产出 GDS"就把缺项当成存在。
 */
export const ORFS_DOWNLOAD_LIMIT = 64 * 1024 ** 2;
/** DEF parsing runs in a Worker and already has independent geometry budgets. */
export const ORFS_DEF_PREVIEW_LIMIT = 128 * 1024 ** 2;

export type OrfsArtifactRole = "layout" | "netlist" | "timing" | "report" | "input" | "other";

/** 后缀 → 角色；按数组顺序首次匹配，`.rpt` 之类文本产物归入 report。 */
const ROLE_BY_SUFFIX: readonly { suffix: string; role: OrfsArtifactRole }[] = [
  { suffix: ".gds", role: "layout" },
  { suffix: ".def", role: "layout" },
  { suffix: ".odb", role: "layout" },
  // `.sv` 必须排在 `.v` 前：`foo.sv` 同样以 `.v` 结尾，反过来会把源文件误判成网表。
  { suffix: ".sv", role: "input" },
  { suffix: ".v", role: "netlist" },
  { suffix: ".spef", role: "timing" },
  { suffix: ".sdc", role: "timing" },
  { suffix: ".rpt", role: "report" },
  { suffix: ".json", role: "report" },
  { suffix: ".log", role: "report" },
  { suffix: ".xml", role: "report" },
];

export function orfsArtifactRole(name: string): OrfsArtifactRole {
  const lower = name.toLowerCase();
  return ROLE_BY_SUFFIX.find((entry) => lower.endsWith(entry.suffix))?.role ?? "other";
}

export interface OrfsArtifactRow extends OrfsArtifactView {
  role: OrfsArtifactRole;
}

/** 归档名单的展示顺序：先能支撑专业视图的正文，再按键名稳定排序。 */
const ROLE_ORDER: readonly OrfsArtifactRole[] = ["layout", "netlist", "timing", "report", "input", "other"];

export function orfsArtifactRows(artifacts: readonly OrfsArtifactView[]): OrfsArtifactRow[] {
  return artifacts
    .map((item) => ({ ...item, role: orfsArtifactRole(item.name) }))
    .sort((left, right) => ROLE_ORDER.indexOf(left.role) - ROLE_ORDER.indexOf(right.role)
      || left.name.localeCompare(right.name));
}

/** 视图前需要哪类正文：名单里没有 layout 产物时，物理视图只能是清单，不能是图形。 */
export function orfsHasLayoutBody(artifacts: readonly OrfsArtifactView[]): boolean {
  return artifacts.some((item) => orfsArtifactRole(item.name) === "layout");
}
