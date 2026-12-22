/**
 * IDE v1 验证侧客户端：Verification Workflow、Task binding、
 * Plan 完整输入、Simulator Profile 与提交前预检。
 *
 * 与 ideDesigns.ts 的边界完全一致：同一批 canonical URL 按 Accept 分流，
 * 这里固定 opt-in `application/vnd.chipdesign.ide.v1+json`，不做静默降级；
 * 会话、CSRF、401 与错误体解析复用同一个传输层。
 *
 * 键名以服务端 DTO 的 **alias** 为准（`schema`、节点的 `id`、数据边的 `from`/`to`）：
 * FastAPI 的 response_model 默认按别名序列化，请求体又要求同一别名
 * （领域 Contract 没有 populate_by_name），因此读写两侧都是别名形态。
 *
 * 两个画布刻意分成两个模块：这里只有 verification-workflow@1 的图，
 * RTL 结构画布的状态与写入口都在 ideDesigns.ts，二者不得互相复用类型或路径。
 */
import type { IdeTransport, IdePage, IdeResource } from "./ideDesigns";
import type { SpaceRefV3 } from "./enterprise";

// ------------------------------------------------------------------ 工作流图

export type IdeWorkflowNodeKind =
  | "analysis"
  | "lint"
  | "simulation"
  | "formal"
  | "coverage"
  | "mutation"
  | "synthesis"
  | "netlist"
  | "schematic"
  | "demo_backend"
  | "ppa"
  | "openroad"
  | "agent_debug"
  | "rtl_patch"
  | "reverification";

export type IdeGateMode = "all" | "any";
export type IdeControlTrigger = "on_success" | "on_failure" | "on_terminal";
export type IdeNodeReadiness = "ready" | "not_ready" | "unknown";

export interface IdeWorkflowPosition {
  x: number;
  y: number;
}

export interface IdeWorkflowNode {
  id: string;
  kind: IdeWorkflowNodeKind;
  label: string;
  gate: IdeGateMode;
  config: Record<string, unknown>;
  position: IdeWorkflowPosition | null;
}

export interface IdeDataEdge {
  source: string;
  /** 源端口名（DTO 别名就是 `from`/`to`，不是内部字段名）。 */
  from: string;
  target: string;
  to: string;
}

export interface IdeControlEdge {
  source: string;
  target: string;
  trigger: IdeControlTrigger;
}

export interface IdeWorkflowGraph {
  schema: 1;
  nodes: IdeWorkflowNode[];
  data_edges: IdeDataEdge[];
  control_edges: IdeControlEdge[];
}

export interface IdeDiagnostic {
  code: string;
  level: "error" | "warning";
  message: string;
  node_id: string | null;
  field: string | null;
}

/** 环境判定：图画得对但本机跑不动，与结构错误分栏，不能合成同一种红色。 */
export interface IdeBlockedNode {
  node_id: string;
  kind: string;
  reason: "not_ready" | "capability_unknown";
  message: string;
}

export interface IdeWorkflowValidation {
  schema: 1;
  valid: boolean;
  errors: IdeDiagnostic[];
  warnings: IdeDiagnostic[];
  blocked: IdeBlockedNode[];
  node_count: number;
  edge_count: number;
  dag_checksum: string | null;
  batches: string[][];
  compiler_version: number;
}

export interface IdeWorkflowDraft {
  schema: 1;
  task_id: string;
  design_id: string;
  version: number;
  checksum: string;
  semantic_checksum: string | null;
  base_version: number;
  graph: IdeWorkflowGraph | null;
  message: string;
  updated_by: string;
  updated_at: string | null;
  validation: IdeWorkflowValidation | null;
}

export interface IdeWorkflowVersionSummary {
  schema: 1;
  workflow_version_id: string;
  task_id: string;
  design_id: string;
  version: number;
  checksum: string;
  dag_checksum: string;
  compiler_version: number;
  message: string;
  created_by: string;
  created_at: string;
  node_count: number;
  edge_count: number;
}

export interface IdeWorkflowVersion extends IdeWorkflowVersionSummary {
  graph: IdeWorkflowGraph;
  stages: string[];
}

export interface IdeWorkflowVersionCreated {
  schema: 1;
  created: boolean;
  version: IdeWorkflowVersion;
  validation: IdeWorkflowValidation;
}

export interface IdeNodePortInput {
  port: string;
  artifact_type: string;
  required: boolean;
}

export interface IdeNodePortOutput {
  port: string;
  artifact_type: string;
}

/** JSON Schema 片段：Inspector 只能按 properties 生成受控控件，不接受自由文本命令。 */
export interface IdeConfigSchema {
  type?: string;
  title?: string;
  properties?: Record<string, {
    type?: string;
    title?: string;
    default?: unknown;
    enum?: unknown[];
    anyOf?: Array<{ type?: string }>;
    minimum?: number;
    maximum?: number;
  }>;
  required?: string[];
}

export interface IdeWorkflowCapability {
  kind: IdeWorkflowNodeKind;
  display: string;
  inputs: IdeNodePortInput[];
  outputs: IdeNodePortOutput[];
  execution_stage: string | null;
  verdict_source: boolean;
  requires_approval: boolean;
  requires_simulation_evidence: boolean;
  consumes_revision: boolean;
  /** `unknown` 只出现在探测失败时；没探测不等于 ready。 */
  readiness: IdeNodeReadiness;
  config_schema: IdeConfigSchema;
}

export interface IdeWorkflowCapabilityList {
  schema: 1;
  items: IdeWorkflowCapability[];
  compiler_version: number;
}

// ------------------------------------------------------ Task binding 与 Plan 输入

export interface IdeTaskBinding {
  schema: 1;
  task_id: string;
  design_id: string;
  revision_id: string | null;
  plan_version_id: string | null;
  workflow_version_id: string | null;
  simulator_profile_id: string | null;
  binding_version: number;
  checksum: string;
  updated_by: string;
  updated_at: string | null;
}

export interface IdeTaskBindingUpdate {
  schema: 1;
  revision_id: string;
  plan_version_id?: string | null;
  workflow_version_id?: string | null;
  simulator_profile_id?: string | null;
}

export type IdeStageKind =
  | "lint" | "simulation" | "formal" | "synthesis" | "netlist"
  | "coverage" | "mutation" | "schematic" | "demo_backend" | "ppa" | "openroad";

export interface IdeResourceRequest {
  cpus: number;
  memory_mib: number;
  timeout_s: number;
}

export interface IdePlanAsset {
  path: string;
  role: "testbench" | "reference_model" | "assertions" | "constraints" | "support";
  checksum: string;
  size_bytes: number;
}

export interface IdePlanAssets {
  files: IdePlanAsset[];
  expected_tests: number;
  entry_file: string | null;
  notes: string;
}

export interface IdeStageProvider {
  stage: IdeStageKind;
  backend: "local" | "provider";
  provider_id: string | null;
  /** Exact approved EDA provider version; never resolve a mutable latest head at run time. */
  provider_version_id?: string | null;
  recipe: string;
  max_attempts: number;
}

export interface IdeAgentRepairPolicy {
  enabled: boolean;
  max_generations: number;
  max_iterations: number;
  llm_calls_budget: number;
  model_ref: string | null;
}

/** Plan schema 2 的完整输入：一次运行的全部可复现输入都在这里。 */
export interface IdePlanInputPin {
  schema: 2;
  revision_id: string;
  workflow_version_id: string | null;
  simulator_profile_version_id: string | null;
  top_module: string | null;
  resources: IdeResourceRequest;
  accept_clamp: boolean;
  seed: number | null;
  repeats: number;
  providers: IdeStageProvider[];
  assets: IdePlanAssets;
  agent: IdeAgentRepairPolicy;
  notes: string;
}

export interface IdePlanFullInput {
  schema: 2;
  plan_binding_id: string;
  task_id: string;
  design_id: string;
  plan_version_id: string;
  pin: IdePlanInputPin;
  checksum: string;
  created_by: string;
  created_at: string;
}

export interface IdePlanFullInputCreated {
  schema: 2;
  created: boolean;
  binding: IdePlanFullInput;
}

// ------------------------------------------------------------ Simulator Profile

export type IdeProfileState = "ready" | "not_ready" | "unknown";
export type IdeProfileStatus = "active" | "disabled" | "archived";
export type IdeProfileVersionStatus = "active" | "retired";

export interface IdeProfileDiagnostic {
  code: string;
  level: "error" | "warning";
  message: string;
  field: string | null;
}

export interface IdeResourceClamp {
  field: string;
  requested: number;
  approved: number;
  source: string;
}

export interface IdeProfileCapabilities {
  simulator: string;
  experimental: boolean;
  local_runnable: boolean;
  top_level_lang: string;
  trace_formats: string[];
  coverage: boolean;
  stages: string[];
  catalogue_digest: string;
}

export interface IdeProfileResources {
  approved: IdeResourceRequest;
  requested: IdeResourceRequest;
  clamped: IdeResourceClamp[];
}

export interface IdeProfileValidation {
  schema: 1;
  valid: boolean;
  errors: IdeProfileDiagnostic[];
  warnings: IdeProfileDiagnostic[];
  simulator: string;
  local_runnable: boolean;
  catalogue_digest: string;
  availability: IdeProfileState;
  clamped: IdeResourceClamp[];
  capabilities: IdeProfileCapabilities;
  resources: IdeProfileResources;
}

export type IdeHdlStandard =
  | "verilog-2001" | "verilog-2005" | "systemverilog-2012"
  | "systemverilog-2017" | "vhdl-93" | "vhdl-2008";

export type IdeTraceChoice = "none" | "vcd" | "fst";

/** profile 版本正文：没有任何 argv / 镜像 / 宿主路径入口。 */
export interface IdeProfileSpec {
  schema: 1;
  catalogue_profile_id: string;
  hdl_standard: IdeHdlStandard;
  trace_format: IdeTraceChoice;
  coverage: boolean;
  stages: IdeStageKind[];
  resources: IdeResourceRequest;
  provider_id: string | null;
  notes: string;
}

export interface IdeSimulatorProfile {
  schema: 1;
  profile_id: string;
  name: string;
  display_name: string;
  description: string;
  status: IdeProfileStatus;
  default_version: number;
  head_version: number;
  version: number;
  checksum: string;
  created_by: string;
  created_at: string;
  updated_by: string;
  updated_at: string;
}

export interface IdeProfileVersion {
  schema: 1;
  profile_version_id: string;
  profile_id: string;
  version: number;
  simulator: string;
  hdl_standard: string;
  status: IdeProfileVersionStatus;
  checksum: string;
  message: string;
  created_by: string;
  created_at: string;
  spec: IdeProfileSpec;
  capabilities: IdeProfileCapabilities;
  resources: IdeProfileResources;
  local_runnable: boolean;
}

export interface IdeSimulatorProfileDetail extends IdeSimulatorProfile {
  default_version_view: IdeProfileVersion | null;
  availability: IdeProfileState;
  validation: IdeProfileValidation | null;
}

export interface IdeSimulatorProfileCreate {
  schema: 1;
  name: string;
  display_name: string;
  description?: string;
  spec: IdeProfileSpec;
  message?: string;
}

export interface IdeSimulatorProfilePatch {
  schema: 1;
  display_name?: string;
  description?: string;
  default_version?: number;
  status?: IdeProfileStatus;
}

export interface IdeProfileVersionCreate {
  schema: 1;
  spec: IdeProfileSpec;
  message?: string;
  set_default?: boolean;
}

export interface IdeSimulatorProfileCreated {
  schema: 1;
  created: boolean;
  profile: IdeSimulatorProfileDetail;
  version: IdeProfileVersion;
  validation: IdeProfileValidation;
}

export interface IdeSimulatorProfileVersionCreated {
  schema: 1;
  created: boolean;
  profile: IdeSimulatorProfile;
  version: IdeProfileVersion;
  validation: IdeProfileValidation;
}

export interface IdeSimulatorCatalogueEntry {
  catalogue_profile_id: string;
  display_name: string;
  simulator: string;
  experimental: boolean;
  local_runnable: boolean;
  trace_formats: string[];
  coverage: boolean;
  top_level_lang: string;
  hdl_standards: string[];
  description: string;
  digest: string;
  availability: IdeProfileState;
}

export interface IdeSimulatorCatalogue {
  schema: 1;
  items: IdeSimulatorCatalogueEntry[];
}

// -------------------------------------------------------------------- 预检报告

export type IdeStageReadiness =
  | "ready" | "not_ready" | "not_installed" | "license_unavailable" | "unsupported" | "unknown";

export interface IdeStageCapability {
  schema: 1;
  stage: string;
  state: IdeStageReadiness;
  code: string;
  message: string;
  backend: "local" | "provider";
  provider_id: string | null;
  recipe: string;
  max_attempts: number;
  nodes: string[];
}

export interface IdePreflightFinding {
  code: string;
  message: string;
  level: "error" | "warning";
  stage: string | null;
  field: string | null;
}

export interface IdePreviewWorkflowNode {
  node_id: string;
  kind: string;
  stage: string | null;
}

/** 新链路：已发布工作流版本的图投影。 */
export interface IdePreviewWorkflow {
  workflow_version_id: string;
  version: number;
  checksum: string;
  dag_checksum: string;
  compiler_version: number;
  stages: string[];
  execution_stages: string[];
  nodes: IdePreviewWorkflowNode[];
}

/** 旧 Plan（schema 1 正文）只有 profile 名字与版本号：原样透出，不补造图。 */
export interface IdePreviewLegacyWorkflow {
  legacy_workflow_profile: string;
  legacy_workflow_version: number | null;
  legacy_top_module: string | null;
}

export interface IdePreviewProfile {
  profile_id: string;
  profile_name: string;
  profile_version_id: string;
  version: number;
  simulator: string;
  hdl_standard: string;
  catalogue_profile_id: string;
  trace_format: string;
  coverage: boolean;
  approved_stages: string[];
  local_runnable: boolean;
  availability: IdeProfileState;
  checksum: string;
}

export interface IdeResourceLimitEntry {
  max: number;
  source: string;
}

export interface IdeResourceLimits {
  cpus: IdeResourceLimitEntry;
  memory_mib: IdeResourceLimitEntry;
  timeout_s: IdeResourceLimitEntry;
}

export interface IdePreviewResources {
  requested: IdeResourceRequest;
  approved: IdeResourceRequest;
  clamped: IdeResourceClamp[];
  accepted: boolean;
  limits: IdeResourceLimits;
  /** 旧 Plan 分支：没有 schema 2 完整输入，批准值只是正文资源的重算。 */
  legacy: boolean;
}

/** 红线 4 的比对结果：`protected_changed` 非空即不得继续沿用该 Plan 版本。 */
export interface IdePreviewAssets {
  state: "unknown" | "verified" | "drifted";
  file_count: number;
  expected_tests: number;
  protected_digest: string;
  missing: string[];
  changed: string[];
  protected_changed: string[];
}

export interface IdeVerificationPreview {
  schema: 1;
  state: "ready" | "blocked" | "unknown";
  task_id: string;
  design_id: string;
  plan_version_id: string;
  plan_version: number;
  plan_checksum: string;
  /** 旧 Plan 的预检无从确定 Revision，服务端用空串表示，前端不得显示成合法 id。 */
  revision_id: string;
  input_digest: string | null;
  protected_digest: string | null;
  expected_tests: number | null;
  workflow: IdePreviewWorkflow | IdePreviewLegacyWorkflow | null;
  profile: IdePreviewProfile | null;
  resources: IdePreviewResources | null;
  assets: IdePreviewAssets | null;
  stages: IdeStageCapability[];
  blockers: IdePreflightFinding[];
  warnings: IdePreflightFinding[];
  /** 恒为 false：预检没有创建 Run 的代码路径，这个字段是给人看的证据。 */
  created_run: false;
}

export interface IdeVerificationPreviewRequest {
  schema: 1;
  task_id: string;
  plan_version_id: string;
  design_revision_id: string;
}

// ------------------------------------------------------ EDA Provider 生命周期
export type IdeEdaStatus = "pending" | "active" | "blocked" | "disabled" | "archived";
export type IdeLicenseState = "available" | "unavailable" | "not_required" | "not_reported";
export interface IdeProviderTimeouts {
  connect_s: number; discover_s: number; submit_s: number; query_s: number;
  cancel_s: number; collect_s: number; poll_interval_s: number;
}
export interface IdeEdaSpec {
  schema: 1;
  vendor: string;
  protocol: "mcp" | "http" | "rpc";
  adapter_version: string;
  endpoint_id: string;
  endpoint: string;
  secret_ref: string | null;
  timeouts: IdeProviderTimeouts;
  notes: string;
}
export interface IdeEdaTool {
  name: string; version: string; adapter: string; parser: string;
  stages: string[]; native_report: string; license_state: IdeLicenseState; signoff: false;
}
export interface IdeEdaProbe {
  probe_id: string;
  state: "running" | "passed" | "failed";
  started_at: string;
  finished_at: string | null;
  created_by: string;
  remote_job_id: string | null;
  capability_digest: string | null;
  findings: null | {
    reachable: boolean; protocol_ok: boolean; auth_ok: boolean;
    license: IdeLicenseState; observed_vendor: string | null; protocol_version: string | null;
    tools: IdeEdaTool[];
    failure: "not_installed" | "license_unavailable" | "unsupported" | "unreachable" | "denied"
      | "auth_failed" | "protocol_mismatch" | "timeout" | "uncertain" | "lost" | null;
    detail: string; transport: "http" | "mcp" | "scripted" | "local"; ran_simulation: false;
  };
}
export interface IdeEdaSummary {
  schema: 1; provider_version_id: string; provider_id: string; version: number;
  status: IdeEdaStatus; vendor: string; protocol: IdeEdaSpec["protocol"];
  endpoint_id: string; granted_stages: string[]; source_probe_id: string | null;
  unified_stages?: string[];
  created_by: string; created_at: string;
}
export interface IdeEdaDetail {
  unified_stages?: string[];
  schema: 1; provider_version_id: string; provider_id: string; tenant_id: string;
  version: number; status: IdeEdaStatus; spec: IdeEdaSpec; granted_stages: string[];
  tools: Array<Omit<IdeEdaTool, "license_state" | "signoff"> & { license: IdeLicenseState }>;
  approved_adapters: [string, string][]; source_probe_id: string | null;
  capability_digest: string | null; license_state: IdeLicenseState | null;
  created_by: string; created_at: string; connection: IdeEdaProbe | null; probe_count: number;
  facts: { registered: boolean; probe_passed: boolean; license_available: boolean; simulation_passed: false };
}
export interface IdeEdaPage<T> { items: T[]; truncated: boolean }

export interface IdePageQuery {
  limit?: number;
  cursor?: string;
}

function pagePath(base: string, query: object): string {
  const params = new URLSearchParams();
  // 只拼接标量参数：undefined / null / 空串一律省掉，游标与 limit 缺席时让服务端用默认值。
  Object.entries(query as Record<string, unknown>).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== "") {
      params.set(key, String(value));
    }
  });
  const text = params.toString();
  return text ? `${base}?${text}` : base;
}

/** 同一会话的验证侧 IDE 契约；入口全部固定在显式 workspace 内。 */
export function bindIdeVerification(transport: IdeTransport, scope: SpaceRefV3) {
  const e = encodeURIComponent;
  const root = `/api/v3/workspaces/${[scope.tenant, scope.project, scope.workspace].map(e).join("/")}`;
  const task = (taskId: string) => `${root}/tasks/${e(taskId)}`;
  const plans = (taskId: string) => `${task(taskId)}/plan-versions`;
  const profiles = `${root}/simulator-profiles`;
  const profile = (id: string) => `${profiles}/${e(id)}`;

  async function read<T>(path: string, signal?: AbortSignal): Promise<IdeResource<T>> {
    const response = await transport(path, { signal });
    return { body: (await response.json()) as T, etag: response.headers.get("ETag") };
  }

  async function readBody<T>(path: string, signal?: AbortSignal): Promise<T> {
    return (await read<T>(path, signal)).body;
  }

  async function write<T>(
    method: "PUT" | "PATCH" | "POST",
    path: string,
    body: unknown,
    extra: Record<string, string> = {},
  ): Promise<IdeResource<T>> {
    const response = await transport(path, {
      method,
      headers: { "Content-Type": "application/json", ...extra },
      body: JSON.stringify(body),
    }, true);
    return { body: (await response.json()) as T, etag: response.headers.get("ETag") };
  }

  /** 无请求体的 POST（校验/发布类）：仍走 CSRF 与错误体解析，不能降级成 GET。 */
  async function post<T>(path: string, body?: unknown): Promise<IdeResource<T>> {
    if (body === undefined) {
      const response = await transport(path, { method: "POST" }, true);
      return { body: (await response.json()) as T, etag: response.headers.get("ETag") };
    }
    return write<T>("POST", path, body);
  }

  return {
    // ------------------------------------------------------------- 工作流画布
    workflowDraft: (taskId: string, signal?: AbortSignal) =>
      read<IdeWorkflowDraft>(`${task(taskId)}/workflow/draft`, signal),
    /** 草稿整体回写：If-Match 只能来自刚读到的 draft 响应。 */
    saveWorkflowDraft: (taskId: string, graph: IdeWorkflowGraph, message: string, ifMatch: string) =>
      write<IdeWorkflowDraft>("PUT", `${task(taskId)}/workflow/draft`, { schema: 1, graph, message }, {
        "If-Match": ifMatch,
      }),
    /** graph 省略时校验服务端已存草稿 head：画布没保存也能点校验。 */
    validateWorkflow: (taskId: string, graph?: IdeWorkflowGraph) =>
      post<IdeWorkflowValidation>(`${task(taskId)}/workflow/validate`, { schema: 1, graph: graph ?? null }),
    /** 发布只带说明：图一律取服务端草稿 head，客户端传不进第二张图。 */
    publishWorkflow: (taskId: string, message: string, ifMatch: string) =>
      write<IdeWorkflowVersionCreated>("POST", `${task(taskId)}/workflow/versions`, { schema: 1, message }, {
        "If-Match": ifMatch,
      }),
    workflowVersions: (taskId: string, query: IdePageQuery = {}, signal?: AbortSignal) =>
      readBody<IdePage<IdeWorkflowVersionSummary>>(pagePath(`${task(taskId)}/workflow/versions`, query), signal),
    workflowVersion: (taskId: string, versionId: string, signal?: AbortSignal) =>
      readBody<IdeWorkflowVersion>(`${task(taskId)}/workflow/versions/${e(versionId)}`, signal),
    /** 节点库：端口与配置 JSON Schema 都来自服务端 catalogue，前端不自造节点种类。 */
    workflowCapabilities: (taskId: string, signal?: AbortSignal) =>
      readBody<IdeWorkflowCapabilityList>(`${task(taskId)}/workflow/capabilities`, signal),

    // ----------------------------------------------------------- Task 绑定
    binding: (taskId: string, signal?: AbortSignal) => read<IdeTaskBinding>(`${task(taskId)}/binding`, signal),
    /** PUT 是整体替换：省略的指针即清空，因此必须带上刚读到的 ETag。 */
    setBinding: (taskId: string, body: IdeTaskBindingUpdate, ifMatch: string) =>
      write<IdeTaskBinding>("PUT", `${task(taskId)}/binding`, body, { "If-Match": ifMatch }),

    // ------------------------------------------------------- Plan 完整输入
    fullInput: (taskId: string, planVersionId: string, signal?: AbortSignal) =>
      readBody<IdePlanFullInput>(`${plans(taskId)}/${e(planVersionId)}/full-input`, signal),
    /** 完整输入一经登记不可编辑：换内容只能新建 Plan 版本。 */
    pinFullInput: (taskId: string, planVersionId: string, pin: IdePlanInputPin, key: string) =>
      write<IdePlanFullInputCreated>("PUT", `${plans(taskId)}/${e(planVersionId)}/full-input`, { schema: 2, pin }, {
        "Idempotency-Key": key,
      }),

    // ---------------------------------------------------- Simulator Profile
    simulatorProfiles: (query: IdePageQuery & { status?: IdeProfileStatus } = {}, signal?: AbortSignal) =>
      readBody<IdePage<IdeSimulatorProfile>>(pagePath(profiles, query), signal),
    /** 批准目录：前端只能从这里选配方，仿真器名与本地可执行性都由服务端反查。 */
    simulatorCatalogue: (includeExperimental = true, signal?: AbortSignal) =>
      readBody<IdeSimulatorCatalogue>(`${root}/simulator-catalogue?include_experimental=${includeExperimental}`, signal),
    /** 不落库的校验：向导页实时提示用，无副作用。 */
    previewProfile: (spec: IdeProfileSpec) => post<IdeProfileValidation>(`${profiles}/preview`, { schema: 1, spec }),
    createProfile: (body: IdeSimulatorProfileCreate, key: string) =>
      write<IdeSimulatorProfileCreated>("POST", profiles, body, { "Idempotency-Key": key }),
    profile: (id: string, signal?: AbortSignal) => read<IdeSimulatorProfileDetail>(profile(id), signal),
    /** 改状态与改元数据互斥，服务端会把混在一起的需求判为 422。 */
    patchProfile: (id: string, body: IdeSimulatorProfilePatch, ifMatch: string) =>
      write<IdeSimulatorProfileDetail>("PATCH", profile(id), body, { "If-Match": ifMatch }),
    profileVersions: (id: string, query: IdePageQuery = {}, signal?: AbortSignal) =>
      readBody<IdePage<IdeProfileVersion>>(pagePath(`${profile(id)}/versions`, query), signal),
    /** 新正文版本：If-Match 绑 head，正文相同由服务端去重，因此不需要幂等键。 */
    addProfileVersion: (id: string, body: IdeProfileVersionCreate, ifMatch: string) =>
      write<IdeSimulatorProfileVersionCreated>("POST", `${profile(id)}/versions`, body, { "If-Match": ifMatch }),
    setProfileVersionStatus: (id: string, version: number, status: IdeProfileVersionStatus, ifMatch: string) =>
      write<IdeProfileVersion>("PATCH", `${profile(id)}/versions/${version}`, { schema: 1, status }, {
        "If-Match": ifMatch,
      }),
    /** 对已存版本重跑校验：结果反映本次 catalogue 与本机探测，不是历史缓存。 */
    validateProfile: (id: string, version?: number) =>
      post<IdeProfileValidation>(`${profile(id)}/validate${version ? `?version=${version}` : ""}`),

    // ---------------------------------------------------- EDA Provider 管理
    edaProviders: (signal?: AbortSignal) =>
      readBody<IdeEdaPage<IdeEdaSummary>>(`${root}/eda-providers?limit=200`, signal),
    edaProvider: (id: string, versionId?: string, signal?: AbortSignal) =>
      read<IdeEdaDetail>(pagePath(`${root}/eda-providers/${e(id)}`, { provider_version_id: versionId }), signal),
    registerEdaProvider: (id: string, spec: IdeEdaSpec) =>
      write<IdeEdaDetail>("POST", `${root}/eda-providers`, { schema: 1, provider_id: id, spec }),
    testEdaConnection: async (id: string, versionId: string, key: string): Promise<IdeEdaProbe> => {
      const response = await transport(pagePath(`${root}/eda-providers/${e(id)}/connection-tests`, {
        provider_version_id: versionId,
      }), { method: "POST", headers: { "Idempotency-Key": key } }, true);
      return response.json() as Promise<IdeEdaProbe>;
    },
    edaProbe: (id: string, probeId: string, signal?: AbortSignal) =>
      readBody<IdeEdaProbe>(`${root}/eda-providers/${e(id)}/connection-tests/${e(probeId)}`, signal),
    edaProbes: (id: string, versionId: string, signal?: AbortSignal) =>
      readBody<IdeEdaPage<IdeEdaProbe>>(pagePath(`${root}/eda-providers/${e(id)}/connection-tests`, {
        provider_version_id: versionId,
      }), signal),
    approveEdaProvider: (id: string, versionId: string, probeId: string) =>
      write<IdeEdaDetail>("POST", `${root}/eda-providers/${e(id)}/approvals`, {
        schema: 1, provider_version_id: versionId, probe_id: probeId,
      }),
    changeEdaStatus: (id: string, versionId: string, status: "blocked" | "disabled" | "archived", expected: IdeEdaStatus) =>
      write<IdeEdaDetail>("POST", `${root}/eda-providers/${e(id)}/status`, {
        schema: 1, provider_version_id: versionId, status, expected_status: expected,
      }),

    // -------------------------------------------------------------- 预检
    /** 提交前预检：展开全部固定输入与能力判定，不创建 Run，也不返回 ETag。 */
    verificationPreview: (designId: string, body: IdeVerificationPreviewRequest) =>
      post<IdeVerificationPreview>(`${root}/designs/${e(designId)}/verification-previews`, body),
  };
}

export type IdeVerificationClient = ReturnType<typeof bindIdeVerification>;
