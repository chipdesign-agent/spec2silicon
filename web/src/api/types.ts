/**
 * v2 HTTP 契约的 TypeScript 镜像。
 *
 * 字段与服务端一一对应，来源：
 * - ``app/api/v2/schemas.py``（请求、视图、健康检查）
 * - ``app/workflow/v2/schemas.py``（报告与各类工具证据）
 * - ``app/runtime/isolation.py``（隔离描述）
 * 服务端 ``extra="forbid"``：这里多写字段不会被接受，少写字段会被静默忽略，
 * 所以类型只描述服务端真实会返回的内容。
 */

export type DesignId = "fifo" | "async_fifo" | "apb" | "uart" | "spi" | "axi_lite";

export type ArtifactKind =
  | "SPEC"
  | "RTL"
  | "TESTBENCH"
  | "REFERENCE_MODEL"
  | "RESULTS_XML"
  | "LOG"
  | "WAVEFORM"
  | "COVERAGE"
  | "FORMAL"
  | "BACKEND"
  | "MUTATION"
  | "REPORT"
  | "ENVIRONMENT";

/** API 运行状态：比域模型多 ERROR（未预期异常）与 INTERRUPTED（服务重启恢复）。 */
export type RunStatus =
  | "PENDING"
  | "RUNNING"
  | "PASSED"
  | "FAILED"
  | "BLOCKED"
  | "INTERRUPTED"
  | "ERROR";

/** 报告里的整体状态：没有 ERROR 这一档。 */
export type ReportRunStatus =
  | "PENDING"
  | "RUNNING"
  | "PASSED"
  | "FAILED"
  | "BLOCKED"
  | "INTERRUPTED";

export type StageName =
  | "spec"
  | "design"
  | "lint"
  | "visible"
  | "debug"
  | "hidden"
  | "coverage"
  | "mutation"
  | "formal"
  | "synth"
  | "schematic"
  | "backend";

export type StageStatus =
  | "PENDING"
  | "RUNNING"
  | "PASSED"
  | "FAILED"
  | "BLOCKED"
  | "NOT_INSTALLED"
  | "LICENSE_UNAVAILABLE"
  | "UNSUPPORTED"
  | "ERROR"
  | "TIMEOUT"
  | "INTERRUPTED";

/** 形式任务用的是枚举 ToolStatus（没有 TIMEOUT）；综合/后端用的是带 TIMEOUT 的字面量。 */
export type ToolStatus =
  | "OK"
  | "NOT_INSTALLED"
  | "LICENSE_UNAVAILABLE"
  | "UNSUPPORTED"
  | "ERROR";

export type EdaToolStatus = ToolStatus | "TIMEOUT";

export type SimulationStatus = "PASSED" | "FAILED" | "UNKNOWN";

export type TraceFormat = "none" | "vcd" | "fst";

/** 续跑入口阶段：入口之前的证据来自 base run，不重跑。 */
export type ResumeStage = "design" | "verify" | "eda";

/** 工具证据阶段：续跑时可以把 eda 入口收窄到其中一部分。 */
export type EdaStageName = "coverage" | "mutation" | "formal" | "synth" | "schematic" | "backend";

export type IsolationMode = "docker" | "none";

// --------------------------------------------------------------------- Artifact

export interface ArtifactRef {
  run_id: string;
  name: string;
  version: number;
  filename: string;
  checksum: string;
  size_bytes: number;
  media_type: string;
  kind: ArtifactKind;
  phase: string | null;
  created_at: string;
  duplicate_of: number | null;
}

/** 运行详情里的产物摘要：不含 uri/checksum；契约端点 ``/v2/runs/{id}/artifacts`` 仍返回完整视图。 */
export interface ArtifactSummary {
  name: string;
  version: number;
  filename: string;
  size_bytes: number;
  media_type: string;
  kind?: ArtifactKind | null;
}

export interface ArtifactView {
  name: string;
  version: number;
  filename: string;
  checksum: string;
  size_bytes: number;
  media_type: string;
  kind: ArtifactKind;
  uri: string;
}

// ---------------------------------------------------------------------- 设计

export interface PortView {
  name: string;
  direction: "input" | "output" | "inout";
  width: number;
}

export interface ParameterView {
  name: string;
  value: number | string;
}

export interface ClockView {
  name: "main" | "write" | "read";
  clock: string;
  edge: "posedge";
  reset: string;
  reset_active: 0 | 1;
  reset_timing: "synchronous" | "asynchronous";
}

export interface RegisteredFormalTask {
  schema_version: 1;
  id: string;
  purpose: "prove_safety" | "bmc_integrity_progress" | "cover_reachability";
  design: DesignId;
  verification_package: "enhanced-v1";
  parameters: Record<string, number>;
  mode: "prove" | "bmc" | "cover";
  depth: number;
  engine: "smtbmc z3";
  source: string;
  template: string;
  top: string;
  clocks: string[];
  assumptions: string[];
  properties: Array<{ name: string; kind: "assert" | "cover"; scope: string }>;
  structure_dependencies: string[];
  signoff: false;
  simulation_pass: false;
}

/** 对外只暴露声明的 name/mode/depth；脚本路径与登记清单留在服务端。 */
export interface FormalTaskView {
  name: string;
  mode: "bmc" | "prove" | "cover";
  depth: number;
}

export type VerificationPackage = "legacy" | "enhanced-v1";

export interface Scene {
  id: "data" | "boundary" | "timing" | "backpressure" | "configuration" | "reset";
  title: string;
  requirements: string[];
  test: string;
  bin_axes: Record<string, string[]>;
  formal_properties: string[];
}

export interface SceneManifest {
  schema_version: 1;
  verification_package: "enhanced-v1";
  specification_version: 2;
  design: DesignId;
  parameter_values: Record<string, number[]>;
  suite: string;
  scenes: Scene[];
  private_ids: string[];
}

export interface FunctionalAssessment {
  schema_version: 1;
  status: "evaluated" | "unknown";
  reason: string;
  report: ArtifactRef | null;
  mandatory_total: number;
  hit: number | null;
  missing_bins: string[];
  bundle_digest: string | null;
  verification_digest: string | null;
  scene_manifest_checksum?: string | null;
}

export interface DesignSpec {
  design: DesignId;
  title: string;
  version: number;
  parameters: Record<string, number | string>;
  ports: Array<PortView & { description?: string }>;
  functional_requirements: Array<{ id: string; statement: string; source: "user" | "golden" | "derived" }>;
  corner_cases: Array<{ id: string; condition: string; expected: string }>;
  reset_strategy: string;
  clocking: string;
}

export interface BundleSource {
  path: string;
  role: "source" | "header";
  text: string;
}

export interface BundleInput {
  kind: "bundle";
  top: string;
  entry_file: string;
  files: BundleSource[];
  include_dirs: string[];
  parameters: Record<string, number>;
}

export interface RTLBundle {
  schema_version: 1;
  /** 服务端根据完整清单计算的身份；旧响应缺失时保持unknown。 */
  digest?: string;
  top: string;
  entry_file: string;
  files: Array<{ path: string; role: "source" | "header"; artifact: ArtifactRef }>;
  include_dirs: string[];
  parameters: Record<string, number>;
}

export interface VisibleSuiteView {
  module: string;
  visibility: "visible" | "hidden";
  expected_tests: number;
}

/** ``/v2/designs`` 的安全投影：服务器侧路径、配置指纹与文件清单不出现。 */
export type DesignDifficulty = "beginner" | "basic" | "intermediate" | "advanced";
export type ResourceProfile = "small" | "medium" | "large";

export interface DesignView {
  design: DesignId;
  top: string;
  display_name?: string | null;
  summary?: string | null;
  difficulty?: DesignDifficulty | null;
  assets?: { label: string; kind: string }[];
  level: "L0" | "L1" | "L2" | "L3" | "L4";
  ports: PortView[];
  parameters: ParameterView[];
  clocks: ClockView[];
  visible_tests: number;
  hidden_tests: number;
  formal_tasks: FormalTaskView[];
  verification_package: VerificationPackage;
  visible_suites: VisibleSuiteView[];
  hidden_suite_present: boolean;
  scene_matrix_present: boolean;
}

export interface DesignList {
  items: DesignView[];
  total: number;
}

export interface DesignConfiguration {
  profile: DesignView;
  specification: DesignSpec;
  parameter_values: Record<string, number[]>;
  scene_matrix?: SceneManifest | null;
}

// ---------------------------------------------------------------------- 请求

export interface WorkflowOptions {
  seed: number;
  timeout_s: number;
  max_debug_attempts: number;
  trace_format: TraceFormat;
  assertions: boolean;
  coverage: boolean;
  coverage_policy?: CoveragePolicy;
  mutation?: boolean;
  mutation_policy?: MutationPolicy;
  formal_tasks: string[];
  synth: boolean;
  schematic: boolean;
  backend: boolean;
  pdk_id: string | null;
}

export type RTLInput =
  | { kind: "registered" }
  | { kind: "inline"; text: string }
  | { kind: "generate" }
  | BundleInput;

export interface ResumeInput {
  base_run_id: string;
  stage: ResumeStage;
}

export interface RunRequest {
  design: DesignId;
  requirement: string;
  /** 省略表示沿用默认：非续跑用注册表 golden，续跑用 base run 的候选 RTL。 */
  rtl?: RTLInput | null;
  spec_source: "registered" | "llm" | "structured";
  specification?: DesignSpec | null;
  verification_package?: VerificationPackage;
  parameters?: Record<string, number> | null;
  llm_mode: "live" | "record" | "replay" | null;
  resource_profile?: ResourceProfile | null;
  /** 省略表示沿用默认：非续跑用服务端默认值，续跑用 base run 的选项。 */
  options?: WorkflowOptions | null;
  resume?: ResumeInput | null;
}

/** ``POST /v2/runs/{id}/rerun`` 的请求体：只需入口阶段，其余从 base run 继承。 */
export interface RerunRequest {
  stage: ResumeStage;
  /** 仅 eda 入口：只重跑这些已启用的 EDA 阶段；省略表示全部已启用阶段。 */
  eda_stages?: EdaStageName[] | null;
  /** 省略表示沿用 base run 的候选 RTL；也可以给 inline / generate。 */
  rtl?: RTLInput | null;
  /** 省略表示沿用 base run 的完整运行选项。 */
  options?: WorkflowOptions | null;
}

// ---------------------------------------------------------------------- 运行

export interface IsolationDescription {
  requested?: IsolationMode;
  effective?: IsolationMode;
  reason?: string;
  unsafe?: boolean;
  image?: string | null;
  /** 执行位置结论：内置沙箱或主机受限执行。 */
  location?: "builtin-sandbox" | "host-restricted";
  limits?: { cpus?: string | number; memory?: string | number; pids_limit?: number };
  resources?: {
    memory_mib?: number;
    timeout_s?: number;
    profile?: string;
    clamped_by?: string[];
  };
  docker?: { status?: string } | null;
}

/** 该次运行**实际生效**的执行环境；旧记录缺失时为 null，不用全局配置补值。 */
export interface RunEnvironment {
  backend_type?: "builtin" | "external";
  trust_level?: "untrusted" | "registered" | "trusted";
  resource_profile?: string;
  cpus?: number;
  memory_mib?: number;
  pids_limit?: number;
  timeout_s?: number;
  clamped_by?: string[];
  simulator?: string;
  simulator_version?: string | null;
  image?: string;
  image_tag?: string;
  location?: "builtin-sandbox" | "host-restricted";
}

export interface RunSummary {
  run_id: string;
  design: DesignId;
  status: RunStatus;
  submitted_at: string;
  started_at: string | null;
  finished_at: string | null;
  isolation: IsolationDescription;
  environment?: RunEnvironment | null;
  artifact_count: number;
  counts: string | null;
  reason?: string | null;
}

export interface RunDetail extends RunSummary {
  /** 服务重启后恢复的记录没有原始请求，这里为 null。 */
  request: RunRequest | null;
  report: WorkflowReport | null;
  report_artifact: ArtifactSummary | null;
  errors: ApiErrorBody[];
  history: string[];
  artifacts: ArtifactSummary[];
}

export interface RunList {
  items: RunSummary[];
  total: number;
  offset?: number;
  limit?: number;
  has_more?: boolean;
  status_counts?: Partial<Record<RunStatus, number>>;
}

export interface RunListQuery {
  offset?: number;
  q?: string;
  status?: RunStatus | null;
  sort?: "newest" | "oldest";
}

export interface ArtifactList {
  items: ArtifactView[];
  total: number;
}

/** 跨 run 检索结果：Artifact 视图 + 所属 run 的身份与状态。 */
export interface ArtifactSearchItem extends ArtifactView {
  run_id: string;
  design: DesignId;
  run_status: RunStatus;
  submitted_at: string;
}

/** ``GET /v2/artifacts`` 的分页描述：只扫描最近 N 个 run，不假装全量。 */
export interface ArtifactSearchPage {
  items: ArtifactSearchItem[];
  /** 扫描范围内的命中总数，可能大于 items 长度。 */
  total: number;
  scanned_runs: number;
  scanned_limit: number;
  /** 为 true 表示还有未扫描的 run，或结果被 limit 截断。 */
  truncated: boolean;
}

export interface RegisteredProfileCapability {
  design: DesignId;
  verification_package: VerificationPackage;
  specification_version: number;
  parameters: Record<string, number>;
  parameter_values: Record<string, number[]>;
  formal_tasks: FormalTaskView[];
  visible_suite_ids: string[];
  hidden_scene_ids: string[];
}

export interface CapabilitiesView {
  api_revision: number;
  declaration_only: true;
  tools_status: "unknown";
  signoff: false;
  features: Record<string, boolean>;
  input_limits: { inline_rtl_bytes: number; bundle_files: number; source_bytes: number; bundle_bytes: number; formal_tasks: number };
  profiles: RegisteredProfileCapability[];
}

/** MinIO 可用性结论：端点、桶名与错误原文不对外。 */
export interface StorageMinioView {
  available: boolean;
  secure: boolean;
}

/** MySQL 元信息索引可用性结论：主机、库名与表名不对外。 */
export interface StorageMySQLView {
  available: boolean;
  table_exists: boolean;
}

/**
 * ``/v2/health`` 的存储构成：字节与元信息各有权威，本地目录在远程模式下只是缓存。
 * 只暴露结论（模式/权威/探活是否成功），不含地址、库名、桶名与错误原文。
 */
export interface StorageHealthView {
  mode: "local" | "remote";
  backend: string;
  byte_authority: "minio" | "local";
  meta_authority: "mysql" | "meta.json";
  local_role: "cache" | "authority";
  probe_ok: boolean;
  minio?: StorageMinioView;
  mysql?: StorageMySQLView;
}

export interface HealthView {
  api_revision?: number;
  storage?: StorageHealthView;
  status: string;
  version: string;
  auth: string;
  isolation: IsolationDescription;
  designs: DesignId[];
  runs: Record<string, number>;
  state: {
    backend: string;
    schema_version: number;
    cors_origins: string[];
    profile?: string;
  };
}

// ---------------------------------------------------------------------- 错误

export interface ValidationItem {
  loc: string[];
  msg: string;
  type: string;
}

export interface ApiErrorBody {
  code: string;
  message: string;
  context?: {
    errors?: ValidationItem[];
    [key: string]: unknown;
  };
}

// ---------------------------------------------------------------------- 证据

/** 续跑溯源：只描述本次从哪里接上，不替代本次证据。 */
export interface ResumedFrom {
  base_run_id: string;
  stage: ResumeStage;
  base_report: ArtifactRef;
  base_rtl_checksum: string;
  base_bundle_digest?: string | null;
  rtl_overridden: boolean;
  /** eda 入口收窄后的实跑阶段；null 表示全部已启用阶段。 */
  eda_stages?: EdaStageName[] | null;
}

export interface CoverageMetric {
  hit: number;
  total: number;
  /** total === 0 时为 null（服务端不把"没有可覆盖点"算成 0%）。 */
  percent: number | null;
}

export interface SimulationEvidence {
  suite?: string | null;
  test_ids?: string[];
  expected_test_ids?: string[];
  run_configuration?: ArtifactRef | null;
  verification_digest?: string | null;
  functional?: FunctionalAssessment | null;
  bundle_digest?: string | null;
  additional_suites?: SimulationEvidence[];
  functional_coverage?: ArtifactRef | null;
  results_xml: ArtifactRef;
  execution: ArtifactRef;
  tests: number;
  failures: number;
  skipped: number;
  expected_tests: number;
  exit_code: number;
  timed_out: boolean;
  failure_window: ArtifactRef | null;
  waveform: ArtifactRef | null;
}

export interface CoveragePolicy {
  mode: "report-only" | "required";
  thresholds?: { line_min?: number | null; toggle_min?: number | null } | null;
  functional_required: boolean;
}

export interface CoverageAssessment {
  status: "not_run" | "unknown" | "evaluated";
  policy: CoveragePolicy;
  metric_checks: { thresholds: NonNullable<CoveragePolicy["thresholds"]>; line_pass: boolean | null;
    toggle_pass: boolean | null; passed: boolean }[];
  functional_pass: boolean | null;
  passed: boolean | null;
  reason_code: string | null;
}

export interface CoverageSuiteEvidence {
  suite: string;
  expected_tests: number;
  expected_test_ids: string[];
  status: StageStatus;
  reason_code: string | null;
  simulation: SimulationEvidence | null;
  measurement_status: "unknown" | "evaluated";
  line: CoverageMetric | null;
  toggle: CoverageMetric | null;
  report: ArtifactRef | null;
  artifacts: ArtifactRef[];
}

export interface CoverageEvidence {
  kind: "coverage";
  schema_version?: 2 | 3;
  execution_passed?: boolean | null;
  policy?: CoveragePolicy;
  quality?: CoverageAssessment | null;
  suites?: CoverageSuiteEvidence[];
  bundle_digest?: string | null;
  verification_digest?: string | null;
  results_xml: ArtifactRef | null;
  execution: ArtifactRef | null;
  line: CoverageMetric | null;
  toggle: CoverageMetric | null;
  tests: number;
  failures: number;
  skipped: number;
  expected_tests: number;
  exit_code: number;
  timed_out: boolean;
}

export interface MutationPolicy {
  mode: "report-only" | "required";
  minimum_score: number | null;
}

export type MutationClass = "acceptance" | "data_path" | "boundary" | "reset" | "timing"
  | "output_hold" | "configuration_hold" | "concurrency";
export type MutationVerdict = "KILLED" | "SURVIVED" | "INVALID" | "TIMEOUT" | "BLOCKED";

export interface MutationEvidence {
  kind: "mutation";
  schema_version: 1;
  design: DesignId;
  verification_package: "enhanced-v1";
  parameters: Record<string, number>;
  bundle_digest: string;
  specification_digest: string;
  verification_digest: string;
  environment_digest: string;
  environment_known: boolean;
  plan_digest: string;
  policy: MutationPolicy;
  control: { status: "PASSED" | "BLOCKED"; golden_digest: string | null;
    expected_suites: number; completed_suites: number; evidence_digest: string; reason_code: string | null };
  entries: Array<{ id: string; category: MutationClass; scene: string; verdict: MutationVerdict;
    candidate_digest: string | null; evidence_digest: string; reason_code: string | null }>;
  quality_status: "unknown" | "evaluated";
  quality_passed: boolean | null;
  report: ArtifactRef;
  simulation_pass: false;
}

export interface FormalTaskEvidence {
  schema_version?: 1 | 2;
  task_manifest?: RegisteredFormalTask | null;
  manifest_artifact?: ArtifactRef | null;
  bundle_digest?: string | null;
  specification_digest?: string | null;
  verification_digest?: string | null;
  cover_hits?: string[];
  signoff?: false;
  task: string;
  mode: "bmc" | "prove" | "cover";
  depth: number;
  tool_status: ToolStatus;
  status: "PASS" | "FAIL" | "UNKNOWN" | "ERROR" | null;
  rtl: ArtifactRef;
  report: ArtifactRef;
  status_file: ArtifactRef | null;
  archive: ArtifactRef | null;
  assertion_check: ArtifactRef | null;
  engine_logs: ArtifactRef[];
  traces: ArtifactRef[];
  assertions: number | null;
  covers: number | null;
}

export interface FormalEvidence {
  kind: "formal";
  isolation: "none" | "docker";
  environment: ArtifactRef | null;
  tasks: FormalTaskEvidence[];
  /** 常量 false：形式结论不替代仿真。 */
  simulation_pass: false;
}

export interface CdcRdcEvidence {
  schema_version: 1;
  status: "not_run" | "UNSUPPORTED" | "CHECKED" | "FAILED";
  design: DesignId;
  verification_package: string;
  bundle_digest: string | null;
  parameters: Record<string, number>;
  adapter: string | null;
  adapter_digest: string | null;
  netlist: ArtifactRef | null;
  execution: ArtifactRef | null;
  synthesis_report: ArtifactRef | null;
  report: ArtifactRef | null;
  checks: Array<{ id: string; scope: string; matched: boolean; reason_code: string | null }>;
  domains: string[];
  reason_code: string | null;
  limitations: string[];
  signoff: false;
  simulation_pass: false;
}

export interface SynthEvidence {
  kind: "synth";
  cdc_rdc?: CdcRdcEvidence | null;
  tool: string;
  top: string;
  tool_status: EdaToolStatus;
  isolation: "none" | "docker";
  cells: number | null;
  cell_types: Record<string, number>;
  area: number | null;
  area_unit: string | null;
  liberty: ArtifactRef | null;
  netlist: ArtifactRef | null;
  netlist_verilog: ArtifactRef | null;
  report: ArtifactRef;
  environment: ArtifactRef | null;
  signoff: false;
  simulation_pass: false;
}

export interface SchematicEvidence {
  kind: "schematic";
  isolation: "none" | "docker";
  cells: number | null;
  connection_bits: number | null;
  svg: ArtifactRef;
  netlist: ArtifactRef;
  execution: ArtifactRef | null;
  report: ArtifactRef;
  simulation_pass: false;
}

export interface BackendEvidence {
  kind: "backend";
  pdk: string;
  tool_status: EdaToolStatus;
  isolation: "none" | "docker";
  flow_steps: string[];
  area_um2: number | null;
  wns_ns: number | null;
  drc_violations: number | null;
  drc_scope: "detailed_router_only";
  timing_scope: "single_corner_global_route_estimate";
  report: ArtifactRef;
  signoff: false;
  simulation_pass: false;
}

export type EdaEvidence =
  | CoverageEvidence
  | FormalEvidence
  | SynthEvidence
  | SchematicEvidence
  | BackendEvidence
  | MutationEvidence;

export interface SourceLocation {
  schema_version: 1;
  tool: "verilator";
  path: string;
  line: number;
  column: number | null;
  severity: "error" | "warning";
  bundle_digest: string;
  artifact: ArtifactRef;
  evidence: ArtifactRef;
}

export interface StageResult {
  source_locations?: SourceLocation[];
  bundle_digest?: string | null;
  stage: StageName;
  status: StageStatus;
  attempt: number;
  rtl_checksum: string | null;
  reason_code: string | null;
  artifacts: ArtifactRef[];
  simulation: SimulationEvidence | null;
  formal_tasks: string[];
  eda: EdaEvidence | null;
}

export interface WorkflowReport {
  schema_version: 2;
  verification_package?: VerificationPackage;
  parameters?: Record<string, number> | null;
  rtl_bundle?: RTLBundle | null;
  scene_matrix?: SceneManifest | null;
  scene_manifest?: ArtifactRef | null;
  run_id: string;
  design: DesignId;
  status: ReportRunStatus;
  simulation_status: SimulationStatus;
  signoff: false;
  options: WorkflowOptions;
  request: ArtifactRef;
  specification: ArtifactRef | null;
  rtl: ArtifactRef | null;
  dependency_manifest: ArtifactRef | null;
  /** 服务端核对依赖Artifact后提供的派生身份；不是执行成功证据。 */
  verification_identity?: {
    verification_digest: string; candidate_digest: string; specification_digest: string;
    profile_checksum: string; environment_complete: boolean; source: ArtifactRef;
  } | null;
  stages: StageResult[];
  /** 非 null 表示这是一次续跑：stages 只含本次实跑的阶段。 */
  resumed_from?: ResumedFrom | null;
}

/**
 * 画布 AI 建议的契约（``POST /v2/canvas/advice``）。
 *
 * 与 ``app/canvas/advice.py`` 一一对应：服务端 ``extra="forbid"``，
 * 请求字段多一个都会被 422 拒绝。建议只是模型输出，不是仿真或形式结论。
 */
export interface CanvasAdvicePort {
  id: string;
  name: string;
  direction: "input" | "output";
  width: number;
}

export interface CanvasAdviceModule {
  id: string;
  name: string;
  kind: "io" | "register" | "counter" | "mux" | "alu" | "logic" | "fifo" | "memory";
  width: number;
  depth?: number | null;
  ports: CanvasAdvicePort[];
}

export interface CanvasAdviceNet {
  from_module: string;
  from_port: string;
  to_module: string;
  to_port: string;
}

export interface CanvasAdviceRequest {
  design: DesignId;
  focus_module_id: string;
  question: string;
  modules: CanvasAdviceModule[];
  nets: CanvasAdviceNet[];
}

export type CanvasAdviceSeverity = "info" | "warning" | "error";
export type CanvasAdviceBasis = "ports" | "wiring" | "specification" | "general";

export interface CanvasAdviceItem {
  title: string;
  detail: string;
  severity: CanvasAdviceSeverity;
  basis: CanvasAdviceBasis;
}

export interface CanvasAdviceContext {
  design: DesignId;
  focus_module: string;
  focus_kind: string;
  specification_version: number;
  specification_digest: string;
  neighbours: number;
  ignored_nets: number;
  undriven_inputs: string[];
  width_mismatches: string[];
}

export interface CanvasAdvice {
  summary: string;
  items: CanvasAdviceItem[];
  generated: true;
  provenance: string;
  model: string | null;
  mode: string;
  context: CanvasAdviceContext;
  disclaimer: string;
}
