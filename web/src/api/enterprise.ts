/**
 * v3 企业 API 客户端（A 批）。
 *
 * 与 v2 客户端的边界：
 * - v2 用 Bearer + sessionStorage；v3 用同源 HttpOnly 会话 Cookie，
 *   因此这里所有请求 ``credentials: "include"``，客户端不接触会话令牌。
 * - 变更请求带 ``X-CSRF-Token``：令牌来自 ``GET /api/v3/auth/session`` 的
 *   ``csrf_token``（CSRF Cookie 的 path 限定在 /api/v3，页面脚本读不到），
 *   仅在拿不到会话响应时才回退读 Cookie。
 * - 企业模式没有匿名入口：401 一律视为未登录，由调用方跳统一 ``/login`` 页。
 */
import { normalizeBaseUrl, parseFilename, readBoundedBlob, toApiError } from "./shared";
import type { CanvasAdvice, CanvasAdviceRequest } from "./canvasAdvice";
import { IDE_MEDIA_TYPE, bindIdeDesigns, type IdeDesignClient } from "./ideDesigns";
import { bindIdeProjects, type IdeProjectClient, type IdeProjectRef } from "./ideProjects";
import { bindWorkspace, type WorkspaceClient } from "./workspace";
import { bindIdentity, type IdentityClient } from "./identity";
import { bindAccessSettings, type AccessSettingsClient } from "./accessSettings";

export type RoleV3 = "viewer" | "auditor" | "developer" | "project_admin" | "tenant_admin";
export const checkoutTokens = new Map<string, string>();
export type VisibilityV3 = "private" | "shared";
export type PrincipalKindV3 = "user" | "service";
export type EnterpriseAuthModeV3 = "oidc" | "local_token" | "local" | "none";

const CSRF_HEADER = "X-CSRF-Token";
const CSRF_COOKIE = "cda_csrf";

export interface RoleViewV3 {
  tenant: string;
  project: string | null;
  workspace: string | null;
  owner: string | null;
  level: string;
  role: RoleV3;
}

export interface ResourceProject {
  tenant_id: string;
  project_id: string;
  display_name: string;
  pending_jobs: number;
  leases: number;
  revision: number;
  state: 'active' | 'archived' | 'trash';
}

export interface SpaceViewV3 {
  tenant: string;
  tenant_name: string;
  project: string | null;
  project_name: string | null;
  workspace: string | null;
  workspace_name: string | null;
  owner: string | null;
  visibility: VisibilityV3 | null;
  role: RoleV3;
}

export interface SessionV3 {
  subject: string;
  kind: PrincipalKindV3;
  display_name: string | null;
  issuer: string;
  via: "session" | "service_token" | "local_token" | "local";
  expires_at: string | null;
  /** 仅 Cookie 会话返回；服务令牌不使用 CSRF。 */
  csrf_token: string | null;
  roles: RoleViewV3[];
  spaces: SpaceViewV3[];
  instance_admin?: boolean;
  auth_method?: string;
  restricted?: boolean;
}

export interface HealthV3 {
  version: string;
  mode: string;
  auth: EnterpriseAuthModeV3;
  oidc_configured: boolean;
  local_login_available: boolean;
  storage_backend: string;
  session_ttl_s: number;
  private_break_glass: boolean;
  legacy_api: boolean;
}

export interface SpaceListV3 {
  items: SpaceViewV3[];
  total: number;
}

export interface SimpleOkV3 {
  ok: boolean;
  detail: string;
}

export interface MembershipTarget {
  tenant: string;
  project: string | null;
  workspace: string | null;
}

export interface MembershipViewV3 {
  subject: string;
  account_name?: string | null;
  role: RoleV3;
  source: string;
  scope_key: string;
}

export interface MembershipListV3 {
  items: MembershipViewV3[];
  total: number;
}

export interface ServiceTokenCreatedV3 {
  token_id: string;
  /** 只在此刻返回一次；服务端只保存哈希。 */
  token: string;
  subject: string;
  scope_key: string;
  role: RoleV3;
  expires_at: string;
}

export interface AuditEventV3 {
  subject: string;
  action: string;
  scope: { tenant: string; project: string | null; workspace: string | null; owner: string | null; level: string };
  outcome: string;
  target_type: string;
  target_id: string;
  request_id: string;
  reason: string;
  context: Record<string, unknown>;
  created_at: string;
}

export interface AuditListV3 {
  items: AuditEventV3[];
  total: number;
}

export type SettingScopeV3 = "personal" | "tenant";
export type SettingKindV3 = "text" | "bool" | "int";
export type SettingValueV3 = string | number | boolean | null;

/** 设置目录项：只描述可填什么，不含取值。 */
export interface SettingSpecV3 {
  key: string;
  section: "connection" | "llm" | "backend" | "resources" | "tokens" | "identity";
  title: string;
  description: string;
  scope: SettingScopeV3;
  kind: SettingKindV3;
  secret: boolean;
  choices: string[];
  min_value: number | null;
  max_value: number | null;
  max_length: number;
}

/** 一项设置的当前值；敏感项的 ``value`` 恒为 null，只有末四位 hint。 */
export interface SettingViewV3 {
  key: string;
  section: "connection" | "llm" | "backend" | "resources" | "tokens" | "identity";
  is_secret: boolean;
  value: SettingValueV3;
  hint: string;
  revision: number;
  updated_at: string;
  updated_by: string;
}

export interface SettingsListV3 {
  tenant: string;
  scope: SettingScopeV3;
  /** 鉴权关闭时为 false：写操作会被服务端 403。 */
  writable: boolean;
  items: SettingViewV3[];
  catalog: SettingSpecV3[];
  total: number;
}

/** 一条模型提供方；密钥只有末四位提示，没有明文字段。 */
export type ModelProtocol = "openai" | "anthropic" | "gemini";
export type ModelSelection = { source: "personal_default" } | { source: "personal" | "organization"; connection_id: string };

export type WorkspaceModelRequest = () => { selection?: ModelSelection; signal: AbortSignal; subject?: string };

export function modelSelectionHeaders(model?: ModelSelection): Record<string, string> {
  return model && model.source !== "personal_default" ? { "X-CDA-Model-Selection": JSON.stringify(model) } : {};
}

export interface ModelTarget {
  target_id: string;
  protocol: ModelProtocol;
  models: string[];
  model_prefixes: string[];
  discover_models: boolean;
}

export interface ModelOption {
  connection_id: string;
  display_name: string;
  protocol: ModelProtocol;
  model: string;
}

export interface ModelConnection extends ModelOption {
  target_id: string;
  revision: number;
  state: "enabled" | "disabled";
  verified_at: string | null;
  secret_present: boolean;
  verified: boolean;
  is_default: boolean;
}

export interface ModelConnectionWrite {
  display_name: string;
  target_id: string;
  model: string;
  enabled: boolean;
  key_action: "keep" | "replace" | "clear";
  api_key?: string;
}

export interface ModelConnections {
  tenant: string;
  subject: string;
  enabled: boolean;
  items: ModelConnection[];
  targets: ModelTarget[];
}

export interface ProviderViewV3 {
  provider_id: string;
  display_name: string;
  base_url: string;
  model: string;
  api_key_hint: string;
  target_id?: string | null;
  protocol?: ModelProtocol | null;
  verified_at?: string | null;
  enabled: boolean;
  is_default: boolean;
  revision: number;
  updated_at: string;
  updated_by: string;
}

export interface ProviderListV3 {
  tenant: string;
  writable: boolean;
  items: ProviderViewV3[];
  total: number;
  managed?: boolean;
  targets?: ModelTarget[];
}

export interface ProviderWriteBodyV3 {
  base_url?: string;
  target_id?: string;
  expected_revision?: number;
  model: string;
  /** 省略表示沿用已存的密文。 */
  api_key?: string;
  display_name?: string;
  enabled?: boolean;
  make_default?: boolean;
}

/** OIDC 配置投影：敏感项只有末四位。 */
export interface OidcConfigViewV3 {
  tenant: string;
  configured: boolean;
  issuer: string;
  client_id: string;
  client_secret_hint: string;
  redirect_uri: string;
  scopes: string;
  groups_claim: string;
  token_auth_method: string;
  source: "none" | "environment" | "database" | "database_partial";
}

/** OIDC 连接测试结论：只报告可达性，不伪造认证成功。 */
export interface OidcConnectionTestResultV3 {
  state: "passed" | "failed" | "running";
  issuer: string;
  authorization_endpoint: string;
  token_endpoint: string;
  jwks_uri: string;
  detail: string;
  elapsed_ms: number;
}

export interface LegacyMappingV3 {
  legacy_run_id: string;
  tenant: string;
  project: string;
  workspace: string;
  owner: string;
  mapped_by: string;
  note: string;
  mapped_at: string;
}

export interface LegacyMappingListV3 {
  items: LegacyMappingV3[];
  total: number;
}

export interface LegacyArtifactSummaryV3 {
  name: string;
  version: number;
  filename: string;
  size_bytes: number;
  media_type: string;
  kind: string | null;
}

export interface LegacyArtifactListV3 {
  items: LegacyArtifactSummaryV3[];
  total: number;
}

export interface LegacyReportStageV3 {
  stage: string;
  status: string;
  attempt?: number;
  [key: string]: unknown;
}

export interface LegacyReportV3 {
  run_id?: string;
  design?: string;
  status?: string;
  simulation_status?: string;
  signoff?: false;
  stages?: LegacyReportStageV3[];
  [key: string]: unknown;
}

export interface LegacyRunDetailV3 {
  run_id: string;
  design: string;
  status: "PENDING" | "RUNNING" | "PASSED" | "FAILED" | "BLOCKED" | "INTERRUPTED" | "ERROR";
  submitted_at: string;
  started_at: string | null;
  finished_at: string | null;
  isolation: Record<string, unknown>;
  environment: Record<string, unknown> | null;
  counts: string | null;
  reason: string | null;
  provenance_status: string;
  archive_classification: string | null;
  report: LegacyReportV3 | null;
  report_artifact: LegacyArtifactSummaryV3 | null;
  errors: Array<Record<string, unknown>>;
  artifact_count: number;
  artifacts: LegacyArtifactSummaryV3[];
}

export interface ArtifactRefV3 {
  run_id: string;
  name: string;
  version: number;
  filename: string;
  checksum: string;
  size_bytes: number;
  media_type: string;
  kind: string;
  phase: string | null;
  created_at: string;
  duplicate_of: number | null;
}

export interface ScopedArtifactListV3 {
  run_id: string;
  attempt: number;
  items: ArtifactRefV3[];
  total: number;
}

// ------------------------------------------------------------------ 作业与执行（C 批）

export type JobStateV3 = "QUEUED" | "PREPARING" | "RUNNING" | "FINALIZING" | "FINISHED";

export type JobOutcomeV3 =
  | "PASSED"
  | "FAILED"
  | "BLOCKED"
  | "TIMEOUT"
  | "OOM"
  | "CANCELED"
  | "INTERRUPTED";

/** 用户可自选整数，不是已探测的宿主配置。 */
export interface ResourceRequestV3 {
  cpus: number;
  memory_mib: number;
  timeout_s: number;
}

export interface ClampEntryV3 {
  requested: number;
  approved: number;
  source: string;
}

export interface JobViewV3 {
  job_id: string;
  tenant: string;
  project: string;
  workspace: string;
  subject: string;
  state: JobStateV3;
  outcome: JobOutcomeV3 | null;
  reason: string;
  priority: number;
  requested: ResourceRequestV3;
  approved: ResourceRequestV3;
  clamped: Record<string, ClampEntryV3>;
  base_run_id: string | null;
  attempt: number;
  worker_id: string | null;
  host_id: string | null;
  queued_at: string;
  deadline_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface JobSubmitBodyV3 {
  /** 只能选部署登记的命令名；argv 由服务端解析。 */
  command: string;
  design_revision_id: string;
  stage?: string;
  params?: Record<string, string>;
  resources?: ResourceRequestV3;
  accept_clamp?: boolean;
  priority?: number;
}

export interface JobSubmitResponseV3 {
  job: JobViewV3;
  created: boolean;
  clamped: Record<string, ClampEntryV3>;
}

export interface JobListV3 {
  items: JobViewV3[];
  total: number;
}

export interface JobCancelResponseV3 {
  job: JobViewV3;
  canceled: boolean;
  detail: string;
}

export interface RunEventV3 {
  run_id: string;
  seq: number;
  kind: string;
  payload: Record<string, unknown>;
  job_id: string | null;
  created_at: string;
}

export interface RunEventPageV3 {
  run_id: string;
  items: RunEventV3[];
  latest_seq: number;
}

export interface ResourceSampleV3 {
  sampled_at: string;
  cpu_percent: number | null;
  cpus_used: number | null;
  memory_used_mib: number | null;
  memory_limit_mib: number | null;
  pids: number | null;
  /** true 表示该点是区间最大值，不是瞬时值。 */
  sampled_max: boolean;
}

export interface ExecutionViewV3 {
  execution_id: string;
  job_id: string;
  attempt: number;
  stage: string;
  state: string;
  exit_code: number | null;
  failure_class: string | null;
  oom_killed: boolean | null;
  container_id: string;
  container_name: string;
  image_reference: string;
  image_id: string;
  approved_cpus: number;
  approved_memory_mib: number;
  observed_cpus: number | null;
  observed_memory_mib: number | null;
  log_available: boolean;
  started_at: string | null;
  finished_at: string | null;
}

export interface ExecutionMetricsV3 {
  execution: ExecutionViewV3;
  samples: ResourceSampleV3[];
  highest_cpu_percent: number | null;
  highest_memory_mib: number | null;
  /** 峰值口径：目前只支持采样值（sampled），不得当作内核峰值展示。 */
  peak_basis: string;
}

export interface ExecutionLogV3 {
  text: string;
  truncated: boolean;
  bytes: number;
  ref: string | null;
}

// ------------------------------------------------------------------ 工具注册与阶段路由（D 批）

export type RegistryStageV3 = "lint" | "sim" | "formal" | "cov" | "synth";
export type EntryKindV3 = "tool" | "component" | "protocol_gateway";
export type SourceKindV3 = "open_source" | "commercial" | "internal" | "protocol";
export type EcosystemV3 =
  | "verilator"
  | "cocotb"
  | "yosys"
  | "sby"
  | "coverage"
  | "openroad"
  | "generic";
export type TransportV3 = "local_process" | "docker" | "mcp" | "http" | "rpc";
export type EntryStatusV3 = "enabled" | "disabled" | "tombstoned";
export type HealthStateV3 = "healthy" | "degraded" | "unhealthy" | "unknown";
export type FormalModeV3 = "prove" | "bmc" | "cover";
export type ParamKindV3 = "string" | "integer" | "boolean";

export interface RegistryFormalTaskViewV3 {
  task_id: string;
  mode: FormalModeV3;
}

export interface RegistryCapabilityViewV3 {
  stage: RegistryStageV3;
  native_report: string;
  equivalence_class: string;
  signoff: boolean;
  formal_tasks: RegistryFormalTaskViewV3[];
}

export interface RegistryParamViewV3 {
  name: string;
  kind: ParamKindV3;
  required: boolean;
  choices: string[];
  minimum: number | null;
  maximum: number | null;
  max_length: number;
}

export interface RegistryRevisionViewV3 {
  revision: number;
  adapter: string;
  parser: string;
  /** 未获批准的 adapter/parser 可登记，但不会进入验证路由。 */
  adapter_approved: boolean;
  schema_digest: string | null;
  command_name: string | null;
  image_digest: string | null;
  endpoint_ref: string | null;
  /** 服务端只回传是否配置了密钥引用，不回传引用名。 */
  has_secret: boolean;
  capabilities: RegistryCapabilityViewV3[];
  params: RegistryParamViewV3[];
  note: string;
  created_by: string;
  created_at: string;
}

export interface RegistryHealthViewV3 {
  state: HealthStateV3;
  /** 已按 TTL 回落：过期时这里是 unknown。 */
  effective_state: HealthStateV3;
  detail: string;
  source: string;
  checked_at: string;
  expires_at: string;
  expired: boolean;
}

export interface RegistryEntryViewV3 {
  entry_id: string;
  kind: EntryKindV3;
  source_kind: SourceKindV3;
  ecosystem: EcosystemV3;
  transport: TransportV3;
  tenant: string;
  project: string | null;
  display_name: string;
  description: string;
  priority: number;
  status: EntryStatusV3;
  current_revision: number;
  revision: RegistryRevisionViewV3;
  health: RegistryHealthViewV3;
  created_by: string;
  created_at: string;
  updated_at: string;
}

export interface RegistryEntryListV3 {
  items: RegistryEntryViewV3[];
  total: number;
}

export interface RegistrySeedResultV3 {
  items: RegistryEntryViewV3[];
  total: number;
}

export interface RegistryEntryQueryV3 {
  tenant: string;
  project?: string | null;
  kind?: EntryKindV3;
  stage?: RegistryStageV3;
  include_disabled?: boolean;
  limit?: number;
}

export interface RegistryFormalTaskBodyV3 {
  task_id: string;
  mode: FormalModeV3;
}

export interface RegistryCapabilityBodyV3 {
  stage: RegistryStageV3;
  native_report: string;
  equivalence_class: string;
  signoff?: boolean;
  formal_tasks?: RegistryFormalTaskBodyV3[];
}

export interface RegistryParamBodyV3 {
  name: string;
  kind?: ParamKindV3;
  required?: boolean;
  choices?: string[];
  minimum?: number;
  maximum?: number;
  max_length?: number;
}

export interface RegistryRevisionBodyV3 {
  adapter: string;
  parser: string;
  schema_digest?: string | null;
  command_name?: string | null;
  image_digest?: string | null;
  endpoint_ref?: string | null;
  secret_ref?: string | null;
  capabilities: RegistryCapabilityBodyV3[];
  params?: RegistryParamBodyV3[];
  note?: string;
}

export interface RegistryEntryCreateBodyV3 {
  tenant: string;
  project?: string | null;
  entry_id: string;
  kind?: EntryKindV3;
  source_kind: SourceKindV3;
  ecosystem: EcosystemV3;
  transport: TransportV3;
  display_name: string;
  description?: string;
  priority?: number;
  revision: RegistryRevisionBodyV3;
}

export interface RegistryHealthBodyV3 {
  tenant: string;
  entry_id: string;
  revision: number;
  state: HealthStateV3;
  detail?: string;
  source?: string;
  ttl_s?: number;
}

export interface ToolSelectionViewV3 {
  entry_id: string;
  revision: number;
  health: HealthStateV3;
  signoff: boolean;
  native_report: string;
  equivalence_class: string;
  entry_kind: EntryKindV3;
  source_kind: SourceKindV3;
  ecosystem: EcosystemV3;
  adapter: string;
  parser: string;
  formal_task_id: string | null;
  formal_mode: FormalModeV3 | null;
}

export interface RejectionViewV3 {
  entry_id: string;
  revision: number;
  reason: string;
  detail: string;
}

export interface RouteDecisionViewV3 {
  stage: RegistryStageV3;
  requested_entry_id: string | null;
  selected: ToolSelectionViewV3 | null;
  fallback: boolean;
  fallback_reason: string;
  strict: boolean;
  params: Record<string, string>;
  /** 每个未选中候选都必须在这里留下原因。 */
  rejections: RejectionViewV3[];
  formal_task_id: string | null;
  formal_mode: FormalModeV3 | null;
  blocked: boolean;
  decided_at: string;
}

export interface ToolRouteBodyV3 {
  tenant: string;
  project?: string | null;
  workspace?: string | null;
  stage: RegistryStageV3;
  requested_entry_id?: string | null;
  params?: Record<string, string>;
  allow_fallback?: boolean;
  allow_unverified_open_source?: boolean;
  require_signoff?: boolean;
  formal_task_id?: string | null;
  formal_mode?: FormalModeV3 | null;
}

export interface ToolBindingBodyV3 {
  stage: RegistryStageV3;
  requested_entry_id?: string | null;
  params?: Record<string, string>;
  allow_fallback?: boolean;
  allow_unverified_open_source?: boolean;
  require_signoff?: boolean;
  formal_task_id?: string | null;
  formal_mode?: FormalModeV3 | null;
}

export interface ToolBindingViewV3 {
  binding_id: string;
  tenant: string;
  project: string;
  workspace: string;
  owner: string;
  run_id: string;
  stage: RegistryStageV3;
  requested_entry_id: string | null;
  requested_revision: number | null;
  entry_id: string;
  revision: number;
  fallback: boolean;
  fallback_reason: string;
  params: Record<string, string>;
  evidence_checksum: string | null;
  created_by: string;
  created_at: string;
  invalidated_at: string | null;
  invalid_reason: string;
  active: boolean;
}

export interface ToolBindingListV3 {
  items: ToolBindingViewV3[];
  total: number;
}

export interface ToolBindingCreatedV3 {
  binding: ToolBindingViewV3;
  decision: RouteDecisionViewV3;
}

/** 工作区三元组；只有工作区能提交 run。 */
export interface SpaceRefV3 {
  tenant: string;
  project: string;
  workspace: string;
}

export interface DownloadedArtifactV3 {
  blob: Blob;
  filename: string;
  checksum: string | null;
  version: string | null;
}

// ------------------------------------------------------------------ RTL Canvas（F 批）

/** 结构元素来源：声明、已批准 parser 提取、未知。 */
export type CanvasSourceKindV3 = "declared" | "tool" | "unknown";
export type CanvasStructureStatusV3 = "declared_only" | "verified" | "unsupported";
export type CanvasExecutionStatusV3 =
  | "idle"
  | "queued"
  | "running"
  | "passed"
  | "failed"
  | "timeout"
  | "blocked"
  | "not_installed"
  | "license_unavailable"
  | "unsupported"
  | "error"
  | "interrupted"
  | "unknown";
export type CanvasToolStateV3 = "unbound" | "selected" | "executed" | "fallback";

export interface CanvasStructuralNodeV3 {
  node_id: string;
  label: string;
  kind: "design" | "port" | "instance" | "domain";
  source: CanvasSourceKindV3;
  direction: "input" | "output" | "inout" | null;
  width: number | null;
  note: string;
}

export interface CanvasStructuralEdgeV3 {
  edge_id: string;
  source_node: string;
  target_node: string;
  label: string;
  source: "tool";
  /** 连线永不提供可执行动作，只用于展示。 */
  executable: false;
}

export interface CanvasProjectionV3 {
  design: string;
  specification_digest: string | null;
  structure_status: CanvasStructureStatusV3;
  structure_source: CanvasSourceKindV3;
  topology_parser: string | null;
  topology_version: string | null;
  nodes: CanvasStructuralNodeV3[];
  edges: CanvasStructuralEdgeV3[];
  clocking: string;
  reset_strategy: string;
  notes: string[];
}

export interface CanvasToolBadgeV3 {
  state: CanvasToolStateV3;
  adapter: string | null;
  ecosystem: string | null;
  note: string;
}

export interface CanvasBundleFileV3 {
  path: string;
  role: "source" | "header";
  artifact: ArtifactRefV3;
}

export interface CanvasAnchorFileV3 {
  path: string;
  role: "source" | "header";
  artifact: ArtifactRefV3;
  checksum: string;
  version: number;
}

export interface CanvasSourceLocationV3 {
  tool: string;
  path: string;
  line: number;
  column: number | null;
  severity: string;
  bundle_digest: string;
  artifact: ArtifactRefV3;
  evidence: ArtifactRefV3;
}

export interface CanvasStageNodeV3 {
  node_id: string;
  stage: string;
  attempt: number;
  execution_status: CanvasExecutionStatusV3;
  /** 已确认提案标签，与 execution_status 相互独立。 */
  modified: boolean;
  graph_revision: string;
  bundle_digest: string | null;
  rtl_checksum: string | null;
  reason_code: string | null;
  artifacts: ArtifactRefV3[];
  evidence: ArtifactRefV3[];
  source_locations: CanvasSourceLocationV3[];
  tool: CanvasToolBadgeV3;
  note: string;
}

export interface CanvasTrajectoryEdgeV3 {
  edge_id: string;
  source_node: string;
  target_node: string;
  kind: "retry" | "repair" | "resume";
}

export interface CanvasNodeAnchorV3 {
  anchor_id: string;
  tenant: string;
  project: string | null;
  workspace: string | null;
  owner: string | null;
  design_id: string;
  run_id: string;
  node_id: string;
  stage: string;
  attempt: number;
  graph_revision: string;
  bundle_digest: string | null;
  rtl_checksum: string | null;
  files: CanvasAnchorFileV3[];
  source_locations: CanvasSourceLocationV3[];
  logs: ArtifactRefV3[];
  evidence: ArtifactRefV3[];
  signals: string[];
  assertions: string[];
  signal_source: "none" | "tool_topology";
  assertion_source: "none" | "formal_task";
  execution_status: CanvasExecutionStatusV3;
  executable: boolean;
  reason: string;
}

export interface CanvasViewV3 {
  run_id: string;
  design: string;
  graph_revision: string;
  bundle_digest: string | null;
  rtl_checksum: string | null;
  specification_digest: string | null;
  files: CanvasBundleFileV3[];
  structure: CanvasProjectionV3;
  trajectory: CanvasStageNodeV3[];
  edges: CanvasTrajectoryEdgeV3[];
  anchors: CanvasNodeAnchorV3[];
  notes: string[];
}

export interface CanvasPatchChangeV3 {
  path: string;
  base_version: number;
  base_checksum: string;
  diff: string;
}

export interface CanvasProposalSummaryV3 {
  proposal_id: string;
  base_run_id: string;
  node_id: string;
  stage: string;
  attempt: number;
  graph_revision: string;
  bundle_digest: string | null;
  instruction_checksum: string;
  patch_checksum: string;
  status: string;
  patch_uri: string;
  created_by: string;
  created_at: string;
  confirmed_by: string | null;
  confirmed_at: string | null;
}

export interface CanvasProposalDetailViewV3 extends CanvasProposalSummaryV3 {
  instruction: string;
  changes: CanvasPatchChangeV3[];
  cross_file: boolean;
  cross_file_paths: string[];
  approval_required: boolean;
  executable: boolean;
  checksum: string;
  notes: string[];
}

export interface CanvasProposalListV3 {
  items: CanvasProposalSummaryV3[];
  total: number;
}

export interface CanvasRerunPlanV3 {
  mode: "new_run" | "resume";
  entry: "spec" | "design" | "verify" | "eda";
  source_node: string | null;
  required_stages: string[];
  reused_stages: string[];
  invalidated_stages: string[];
  evidence_reused: ArtifactRefV3[];
  requires_confirmation: boolean;
  reason: string;
  notes: string[];
}

export interface CanvasReproductionManifestV3 {
  schema_version: 1;
  base_run_id: string;
  design: string;
  specification_digest: string | null;
  base_bundle_digest: string | null;
  base_rtl_checksum: string | null;
  proposal_id: string | null;
  proposal_checksum: string | null;
  entry: string;
  required_stages: string[];
  reused_evidence: ArtifactRefV3[];
  options_digest: string | null;
  isolation: string;
  tool_changes: boolean;
  resource_changes: boolean;
  checksum: string;
}

export interface CanvasPlanViewV3 {
  plan: CanvasRerunPlanV3;
  /** 计划接口从不启动执行；固定为 false，避免 UI 误判。 */
  execution_started: false;
  note: string;
}

export interface CanvasConfirmViewV3 extends CanvasPlanViewV3 {
  proposal_id: string;
  status: string;
  manifest: CanvasReproductionManifestV3;
}

export interface CanvasProposalRequestBodyV3 {
  graph_revision: string;
  bundle_digest: string | null;
  node_id: string;
  instruction: string;
  changes: CanvasPatchChangeV3[];
  cross_file: boolean;
}

export interface CanvasConfirmRequestBodyV3 {
  graph_revision: string;
  bundle_digest: string | null;
}

export interface CanvasRerunRequestBodyV3 {
  node_id: string;
  requested_entry?: "spec" | "design" | "verify" | "eda" | null;
  tool_changed?: boolean;
  resources_changed?: boolean;
}

export interface EnterpriseClientOptions {
  /** 同源部署留空；反向代理或多域部署显式给出，Cookie 仍需同站。 */
  baseUrl?: string;
  fetchImpl?: typeof fetch;
  /** 401 时回调（清空本地会话视图并提示重新登录）。 */
  onUnauthorized?: () => void;
}

export interface EnterpriseClient {
  readonly baseUrl: string;
  identity: IdentityClient;
  access: AccessSettingsClient;
  authMethods(signal?: AbortSignal): Promise<{ local: boolean; sso: boolean; development: boolean }>;
  reauthenticate(password: string): Promise<unknown>;
  reauthenticateSso(): Promise<{ redirect_url: string }>;
  changePassword(current: string, next: string): Promise<unknown>;
  workspace(space: SpaceRefV3, modelRequest?: WorkspaceModelRequest): WorkspaceClient;
  /** IDE v1 契约命名空间：同 URL 按 Accept 分流，只在显式 opt-in 时使用。 */
  ide(space: SpaceRefV3, modelRequest?: WorkspaceModelRequest): IdeDesignClient;
  /** Project 级 IDE v1 契约：metadata 与活动流；成员与 RBAC 仍走既有授权接口。 */
  ideProject(ref: IdeProjectRef): IdeProjectClient;
  /** 整页跳转的 OIDC 登录入口（302 到 IdP）。 */
  loginUrl(returnTo?: string): string;
  health(signal?: AbortSignal): Promise<HealthV3>;
  /** 本地开发者登录；成功后读取新会话并更新内存中的 CSRF 令牌。 */
  localLogin(body: { username: string; password: string }): Promise<SessionV3>;
  session(signal?: AbortSignal): Promise<SessionV3>;
  logout(): Promise<SimpleOkV3>;
  spaces(signal?: AbortSignal): Promise<SpaceListV3>;
  resourceProjects(): Promise<ResourceProject[]>;
  changeProject(row: ResourceProject, target: ResourceProject['state']): Promise<{ok: boolean}>;
  createProject(body: { tenant: string; project: string; display_name?: string }): Promise<SimpleOkV3>;
  createWorkspace(body: {
    tenant: string;
    project: string;
    workspace: string;
    display_name?: string;
    owner?: string;
    visibility?: VisibilityV3;
  }): Promise<SimpleOkV3>;
  setVisibility(body: { tenant: string; project: string; workspace: string; visibility: VisibilityV3 }): Promise<SimpleOkV3>;
  grantMembership(body: {
    subject: string;
    tenant: string;
    project?: string | null;
    workspace?: string | null;
    role: RoleV3;
    expected_role?: RoleV3 | "absent";
  }): Promise<SimpleOkV3>;
  revokeMembership(query: { subject: string; tenant: string; project?: string | null; workspace?: string | null; expected_role?: RoleV3 }): Promise<SimpleOkV3>;
  resolveMember(body: MembershipTarget & { username: string }): Promise<{ subject: string; username: string }>;
  managedMembers(tenant: string, project: string | null, signal?: AbortSignal): Promise<MembershipListV3>;
  members(space: SpaceRefV3, signal?: AbortSignal): Promise<MembershipListV3>;
  issueServiceToken(body: {
    subject: string;
    tenant: string;
    project: string;
    workspace: string;
    role?: RoleV3;
    ttl_s?: number;
  }): Promise<ServiceTokenCreatedV3>;
  revokeServiceToken(tokenId: string): Promise<SimpleOkV3>;
  audit(tenant: string, limit?: number, signal?: AbortSignal): Promise<AuditListV3>;
  /** “我的连接”：只读写当前会话主体自己的行。 */
  personalSettings(tenant: string, signal?: AbortSignal): Promise<SettingsListV3>;
  /** 租户级设置：需要租户管理员，越权 403。 */
  adminSettings(tenant: string, signal?: AbortSignal): Promise<SettingsListV3>;
  /** OIDC 配置投影：只显示脱敏值，需要租户管理员。 */
  oidcConfig(tenant: string, signal?: AbortSignal): Promise<OidcConfigViewV3>;
  /** OIDC 连接测试：只做 discovery + JWKS 可达性，不执行真实登录。 */
  testOidcConnection(tenant: string, idempotencyKey: string, signal?: AbortSignal): Promise<OidcConnectionTestResultV3>;
  putSetting(
    tenant: string,
    scope: SettingScopeV3,
    key: string,
    value: SettingValueV3,
  ): Promise<SettingViewV3>;
  deleteSetting(tenant: string, scope: SettingScopeV3, key: string): Promise<SimpleOkV3>;
  providers(tenant: string, signal?: AbortSignal): Promise<ProviderListV3>;
  putProvider(
    tenant: string,
    providerId: string,
    body: ProviderWriteBodyV3,
    signal?: AbortSignal,
  ): Promise<ProviderViewV3>;
  setDefaultProvider(tenant: string, providerId: string, revision?: number, signal?: AbortSignal): Promise<ProviderViewV3>;
  deleteProvider(tenant: string, providerId: string, revision?: number, signal?: AbortSignal): Promise<SimpleOkV3>;
  testProvider(tenant: string, providerId: string, revision: number, signal?: AbortSignal): Promise<{ state: string; revision: number }>;
  modelConnections(tenant: string, signal?: AbortSignal): Promise<ModelConnections>;
  saveModelConnection(tenant: string, body: ModelConnectionWrite, existing?: ModelConnection, signal?: AbortSignal): Promise<ModelConnection>;
  deleteModelConnection(tenant: string, existing: ModelConnection, signal?: AbortSignal): Promise<SimpleOkV3>;
  setDefaultModelConnection(tenant: string, existing: ModelConnection | null, signal?: AbortSignal): Promise<unknown>;
  probeModelConnection(tenant: string, existing: ModelConnection, kind: "models" | "connection" | "generation", signal?: AbortSignal): Promise<{ state: string; items?: string[]; revision: number }>;
  modelOptions(space: SpaceRefV3, signal?: AbortSignal): Promise<{ personal: ModelConnection[]; organization: ModelOption[] }>;
  mapLegacyRun(body: {
    tenant: string;
    project: string;
    workspace: string;
    legacy_run_id: string;
    note?: string;
  }): Promise<SimpleOkV3>;
  legacyRuns(space: SpaceRefV3, signal?: AbortSignal): Promise<LegacyMappingListV3>;
  legacyRun(space: SpaceRefV3, legacyRunId: string, signal?: AbortSignal): Promise<LegacyRunDetailV3>;
  legacyReport(space: SpaceRefV3, legacyRunId: string, signal?: AbortSignal): Promise<LegacyReportV3>;
  legacyArtifacts(space: SpaceRefV3, legacyRunId: string, signal?: AbortSignal): Promise<LegacyArtifactListV3>;
  scopedArtifacts(
    space: SpaceRefV3,
    baseRunId: string,
    attempt?: number,
    signal?: AbortSignal,
  ): Promise<ScopedArtifactListV3>;
  downloadScoped(
    space: SpaceRefV3,
    baseRunId: string,
    artifact: { name: string; filename: string; version?: number },
    attempt?: number,
    signal?: AbortSignal,
  ): Promise<DownloadedArtifactV3>;
  downloadLegacy(
    space: SpaceRefV3,
    legacyRunId: string,
    artifact: { name: string; filename: string; version?: number },
    signal?: AbortSignal,
  ): Promise<DownloadedArtifactV3>;
  downloadLegacyExport(
    space: SpaceRefV3,
    legacyRunId: string,
    version?: number,
    signal?: AbortSignal,
  ): Promise<DownloadedArtifactV3>;
  /** 提交作业（202）；同一 Idempotency-Key 重放返回 ``created=false``。 */
  submitJob(
    space: SpaceRefV3,
    body: JobSubmitBodyV3,
    idempotencyKey?: string,
    signal?: AbortSignal,
  ): Promise<JobSubmitResponseV3>;
  jobs(space: SpaceRefV3, limit?: number, signal?: AbortSignal): Promise<JobListV3>;
  job(space: SpaceRefV3, jobId: string, signal?: AbortSignal): Promise<JobViewV3>;
  /** 按 job 列出受管 execution（一个作业可含多个 stage）。 */
  jobExecutions(
    space: SpaceRefV3,
    jobId: string,
    signal?: AbortSignal,
  ): Promise<ExecutionViewV3[]>;
  cancelJob(space: SpaceRefV3, jobId: string): Promise<JobCancelResponseV3>;
  /** SSE 不可用时的轮询兜底。 */
  runEventsPage(
    space: SpaceRefV3,
    runId: string,
    afterSeq?: number,
    limit?: number,
    signal?: AbortSignal,
  ): Promise<RunEventPageV3>;
  /** 返回未解析的 SSE 响应体，由调用方逐帧读取。 */
  streamRunEvents(
    space: SpaceRefV3,
    runId: string,
    afterSeq: number,
    signal?: AbortSignal,
  ): Promise<Response>;
  executionMetrics(
    space: SpaceRefV3,
    executionId: string,
    signal?: AbortSignal,
  ): Promise<ExecutionMetricsV3>;
  executionLogs(
    space: SpaceRefV3,
    executionId: string,
    signal?: AbortSignal,
  ): Promise<ExecutionLogV3>;
  // 注册表：读用 GET，管理动作需要 project_admin 及以上。
  registryEntries(query: RegistryEntryQueryV3, signal?: AbortSignal): Promise<RegistryEntryListV3>;
  registryEntry(
    query: RegistryEntryQueryV3 & { entry_id: string; revision?: number },
    signal?: AbortSignal,
  ): Promise<RegistryEntryViewV3>;
  createRegistryEntry(body: RegistryEntryCreateBodyV3): Promise<RegistryEntryViewV3>;
  addRegistryRevision(
    entryId: string,
    body: { tenant: string; revision: RegistryRevisionBodyV3 },
  ): Promise<RegistryEntryViewV3>;
  setRegistryStatus(
    entryId: string,
    body: { tenant: string; status: EntryStatusV3 },
  ): Promise<RegistryEntryViewV3>;
  reportRegistryHealth(body: RegistryHealthBodyV3): Promise<RegistryHealthViewV3>;
  seedRegistry(body: { tenant: string; project?: string | null }): Promise<RegistrySeedResultV3>;
  /** 只做路由计算：返回 selected 与全部淘汰原因，不写绑定。 */
  routeTool(body: ToolRouteBodyV3, signal?: AbortSignal): Promise<RouteDecisionViewV3>;
  toolBindings(space: SpaceRefV3, runId: string, signal?: AbortSignal): Promise<ToolBindingListV3>;
  /** 没有可用工具时服务端返回 503 UNSUPPORTED，调用方不得当成成功。 */
  bindTool(space: SpaceRefV3, runId: string, body: ToolBindingBodyV3): Promise<ToolBindingCreatedV3>;
  attachToolEvidence(
    space: SpaceRefV3,
    runId: string,
    bindingId: string,
    checksum: string,
  ): Promise<ToolBindingViewV3>;
  invalidateToolBindings(space: SpaceRefV3, runId: string, reason: string): Promise<SimpleOkV3>;
  // Canvas：读双视图/锚点；提案与计划只归档，不启动执行。
  canvasAdvice(
    space: SpaceRefV3,
    body: CanvasAdviceRequest,
    signal?: AbortSignal,
  ): Promise<CanvasAdvice>;
  canvas(
    space: SpaceRefV3,
    baseRunId: string,
    attempt?: number,
    signal?: AbortSignal,
  ): Promise<CanvasViewV3>;
  createCanvasProposal(
    space: SpaceRefV3,
    baseRunId: string,
    body: CanvasProposalRequestBodyV3,
    attempt?: number,
  ): Promise<CanvasProposalDetailViewV3>;
  canvasProposals(
    space: SpaceRefV3,
    baseRunId: string,
    limit?: number,
    signal?: AbortSignal,
  ): Promise<CanvasProposalListV3>;
  canvasProposal(
    space: SpaceRefV3,
    baseRunId: string,
    proposalId: string,
    signal?: AbortSignal,
  ): Promise<CanvasProposalDetailViewV3>;
  confirmCanvasProposal(
    space: SpaceRefV3,
    baseRunId: string,
    proposalId: string,
    body: CanvasConfirmRequestBodyV3,
  ): Promise<CanvasConfirmViewV3>;
  canvasRerunPlan(
    space: SpaceRefV3,
    baseRunId: string,
    body: CanvasRerunRequestBodyV3,
    attempt?: number,
  ): Promise<CanvasPlanViewV3>;
  canvasFallback(
    space: SpaceRefV3,
    baseRunId: string,
    attempt?: number,
  ): Promise<CanvasPlanViewV3>;
}

function readCsrfCookie(): string | null {
  if (typeof document === "undefined") {
    return null;
  }
  for (const part of document.cookie.split(";")) {
    const [name, ...rest] = part.trim().split("=");
    if (name === CSRF_COOKIE) {
      return decodeURIComponent(rest.join("="));
    }
  }
  return null;
}

function spacePath(space: SpaceRefV3): string {
  return `/api/v3/workspaces/${encodeURIComponent(space.tenant)}/${encodeURIComponent(
    space.project,
  )}/${encodeURIComponent(space.workspace)}`;
}

function legacyRunPath(space: SpaceRefV3, legacyRunId: string): string {
  return `${spacePath(space)}/legacy-runs/${encodeURIComponent(legacyRunId)}`;
}

function membershipQuery(query: {
  expected_role?: RoleV3;
  subject: string;
  tenant: string;
  project?: string | null;
  workspace?: string | null;
}): string {
  const params = new URLSearchParams({ subject: query.subject, tenant: query.tenant });
  if (query.expected_role) params.set("expected_role", query.expected_role);
  if (query.project) {
    params.set("project", query.project);
  }
  if (query.workspace) {
    params.set("workspace", query.workspace);
  }
  return params.toString();
}

function registryQuery(
  query: RegistryEntryQueryV3 & { entry_id?: string; revision?: number },
): string {
  const params = new URLSearchParams({ tenant: query.tenant });
  if (query.project) {
    params.set("project", query.project);
  }
  if (query.kind) {
    params.set("kind", query.kind);
  }
  if (query.stage) {
    params.set("stage", query.stage);
  }
  if (query.include_disabled !== undefined) {
    params.set("include_disabled", String(query.include_disabled));
  }
  if (query.limit !== undefined) {
    params.set("limit", String(query.limit));
  }
  if (query.revision !== undefined) {
    params.set("revision", String(query.revision));
  }
  return params.toString();
}

export function settingsPath(tenant: string, kind: "personal" | "admin"): string {
  return `/api/v3/settings/${encodeURIComponent(tenant)}/${kind}`;
}

/** 模型提供方不是设置分区：服务端挂在租户级 ``/settings/{tenant}/providers`` 下。 */
function providerPath(tenant: string, providerId?: string): string {
  const base = `/api/v3/settings/${encodeURIComponent(tenant)}/providers`;
  return providerId === undefined ? base : `${base}/${encodeURIComponent(providerId)}`;
}

function modelConnectionPath(tenant: string, existing?: ModelConnection): string {
  const base = `/api/v3/settings/${encodeURIComponent(tenant)}/model-connections`;
  return existing === undefined ? base : `${base}/${encodeURIComponent(existing.connection_id)}`;
}

export function createEnterpriseClient(options: EnterpriseClientOptions = {}): EnterpriseClient {
  const baseUrl = normalizeBaseUrl(options.baseUrl ?? "");
  const doFetch = options.fetchImpl ?? fetch;
  // CSRF 令牌只存内存：它随会话生命周期变化，落盘反而留下过期值。
  let csrfToken: string | null = null;

  async function request(path: string, init: RequestInit = {}, mutating = false): Promise<Response> {
    const headers = new Headers(init.headers);
    const designPath = path.match(/^\/api\/v3\/workspaces\/[^/]+\/[^/]+\/[^/]+\/designs\/[^/?]+/)?.[0];
    const lease = designPath && checkoutTokens.get(designPath);
    if (lease) headers.set("X-CDA-Checkout", lease);
    // 调用方显式声明的 Accept 优先：IDE 契约必须 opt-in，不能被默认 JSON 覆盖。
    if (!headers.has("Accept")) {
      headers.set("Accept", "application/json");
    }
    if (mutating) {
      const csrf = csrfToken ?? readCsrfCookie();
      if (csrf) {
        headers.set(CSRF_HEADER, csrf);
      }
    }
    const response = await doFetch(`${baseUrl}${path}`, {
      ...init,
      headers,
      credentials: "include",
    });
    if (!response.ok) {
      const error = await toApiError(response);
      if (error.status === 401) {
        csrfToken = null;
        options.onUnauthorized?.();
      }
      throw error;
    }
    return response;
  }

  function modelInit(path: string, init: RequestInit, binding?: WorkspaceModelRequest): RequestInit {
    if (!binding || init.method !== "POST" || !/\/(?:canvas\/advice|ai-review|template-advice|region-advice|generate|diagram-sketch|risk-review|workflow\/evolve|physical-exploration\/preview|physical-experiments|debug)$/.test(path)) return init;
    const { selection, signal, subject } = binding();
    signal.throwIfAborted();
    const headers = new Headers(init.headers);
    if (subject) headers.set("X-CDA-Model-Subject", subject);
    for (const [key, value] of Object.entries(modelSelectionHeaders(selection))) headers.set(key, value);
    return { ...init, headers, signal: init.signal ? AbortSignal.any([init.signal, signal]) : signal };
  }

  /** IDE v1 传输：Accept 固定，其余（CSRF / 401 / 错误体）与 legacy 请求完全同源。 */
  function ideRequest(path: string, init: RequestInit = {}, mutating = false): Promise<Response> {
    const headers = new Headers(init.headers);
    headers.set("Accept", IDE_MEDIA_TYPE);
    return request(path, { ...init, headers }, mutating);
  }

  async function getJson<T>(path: string, signal?: AbortSignal): Promise<T> {
    const response = await request(path, { signal });
    return (await response.json()) as T;
  }

  async function mutateWithHeaders<T>(
    method: string,
    path: string,
    body: unknown,
    extra: Record<string, string>,
    signal?: AbortSignal,
  ): Promise<T> {
    const response = await request(
      path,
      {
        method,
        headers: { "Content-Type": "application/json", ...extra },
        body: JSON.stringify(body),
        signal,
      },
      true,
    );
    return (await response.json()) as T;
  }

  /** SSE 不走 JSON 约定：直接返回响应体，由调用方逐帧解析。 */
  async function stream(path: string, signal?: AbortSignal): Promise<Response> {
    const response = await doFetch(`${baseUrl}${path}`, {
      headers: { Accept: "text/event-stream" },
      credentials: "include",
      signal,
    });
    if (!response.ok) {
      const error = await toApiError(response);
      if (error.status === 401) {
        csrfToken = null;
        options.onUnauthorized?.();
      }
      throw error;
    }
    return response;
  }

  async function readText(path: string, signal?: AbortSignal): Promise<ExecutionLogV3> {
    const response = await request(path, { signal });
    return {
      text: await response.text(),
      truncated: response.headers.get("x-log-truncated") === "true",
      bytes: Number(response.headers.get("x-log-bytes") ?? "0"),
      ref: response.headers.get("x-log-ref"),
    };
  }

  async function mutate<T>(method: string, path: string, body: unknown): Promise<T> {
    const response = await request(
      path,
      {
        method,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      },
      true,
    );
    return (await response.json()) as T;
  }

  async function remove<T>(path: string): Promise<T> {
    const response = await request(path, { method: "DELETE" }, true);
    return (await response.json()) as T;
  }

  async function download(
    path: string,
    fallbackName: string,
    signal?: AbortSignal,
    maxBytes?: number,
  ): Promise<DownloadedArtifactV3> {
    const response = await request(path, { signal });
    return {
      blob: maxBytes === undefined ? await response.blob() : await readBoundedBlob(response, maxBytes, signal),
      filename: parseFilename(response.headers.get("content-disposition"), fallbackName),
      checksum: response.headers.get("x-artifact-checksum"),
      version: response.headers.get("x-artifact-version"),
    };
  }

  function artifactQuery(artifact: { version?: number }, extra: Record<string, number> = {}): string {
    const params = new URLSearchParams();
    for (const [key, value] of Object.entries({ ...extra, version: artifact.version })) {
      if (typeof value === "number") {
        params.set(key, String(value));
      }
    }
    const text = params.toString();
    return text ? `?${text}` : "";
  }

  return {
    baseUrl,
    access: bindAccessSettings(getJson, mutateWithHeaders),
    identity: bindIdentity(async <T>(path: string, signal?: AbortSignal): Promise<T> => {
      if (csrfToken === null) {
        const session = await getJson<SessionV3>("/api/v3/auth/session", signal);
        csrfToken = session.csrf_token;
      }
      return getJson<T>(path, signal);
    }, mutateWithHeaders),
    authMethods: (signal) => getJson("/api/v3/auth/methods", signal),
    reauthenticate: (password) => mutate("POST", "/api/v3/auth/reauthenticate", { password }),
    reauthenticateSso: () => mutate("POST", "/api/v3/auth/reauthenticate/oidc", {}),
    changePassword: (current, next) => mutate("POST", "/api/v3/auth/password", { current_password: current, new_password: next }),
    workspace: (space, binding) => bindWorkspace({ getJson, download,
      mutateWithHeaders: async <T>(method: string, path: string, body: unknown, extra: Record<string, string>, signal?: AbortSignal): Promise<T> => {
        const response = await request(path, modelInit(path, { method, signal, body: JSON.stringify(body),
          headers: { "Content-Type": "application/json", ...extra } }, binding), true);
        return await response.json() as T;
      },
      uploadFile: async (path, file, signal) => {
        const response = await request(path, { method: "POST", body: file, signal,
          headers: { "Content-Type": "application/octet-stream" } }, true);
        return await response.json();
      },
    }, space),
    ide: (space, binding) => bindIdeDesigns((path, init = {}, mutating) =>
      ideRequest(path, modelInit(path, init, binding), mutating), space),
    ideProject: (ref) => bindIdeProjects(ideRequest, ref),
    loginUrl: (returnTo = "/") =>
      `${baseUrl}/api/v3/auth/login?return_to=${encodeURIComponent(returnTo)}`,
    health: (signal) => getJson<HealthV3>("/api/v3/health", signal),
    localLogin: async (body) => {
      // 登录 POST 发生在会话建立之前，不能携带旧 CSRF 头，也不能降级成 mutate。
      const response = await request("/api/v3/auth/local/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      await response.json();
      const data = await getJson<SessionV3>("/api/v3/auth/session");
      csrfToken = data.csrf_token;
      return data;
    },
    session: async (signal) => {
      const data = await getJson<SessionV3>("/api/v3/auth/session", signal);
      csrfToken = data.csrf_token;
      return data;
    },
    logout: () => mutate<SimpleOkV3>("POST", "/api/v3/auth/logout", {}),
    spaces: (signal) => getJson<SpaceListV3>("/api/v3/spaces", signal),
    resourceProjects: () => getJson<ResourceProject[]>('/api/v3/resources/projects'),
    changeProject: (row, target) => mutate<{ok: boolean}>('POST',
      `/api/v3/resources/projects/${encodeURIComponent(row.tenant_id)}/${encodeURIComponent(row.project_id)}`,
      {target, revision: row.revision}),
    createProject: (body) => mutate<SimpleOkV3>("POST", "/api/v3/projects", body),
    createWorkspace: (body) => mutate<SimpleOkV3>("POST", "/api/v3/workspaces", body),
    setVisibility: (body) => mutate<SimpleOkV3>("POST", "/api/v3/workspaces/visibility", body),
    grantMembership: (body) => mutate<SimpleOkV3>("POST", "/api/v3/memberships", body),
    resolveMember: (body) => mutate<{ subject: string; username: string }>("POST", "/api/v3/memberships/resolve", body),
    managedMembers: (tenant, project, signal) => {
      const query = new URLSearchParams({ tenant });
      if (project) query.set("project", project);
      return getJson<MembershipListV3>(`/api/v3/memberships?${query}`, signal);
    },
    revokeMembership: (query) => remove<SimpleOkV3>(`/api/v3/memberships?${membershipQuery(query)}`),
    members: (space, signal) =>
      getJson<MembershipListV3>(`${spacePath(space)}/members`, signal),
    issueServiceToken: (body) => mutate<ServiceTokenCreatedV3>("POST", "/api/v3/service-tokens", body),
    revokeServiceToken: (tokenId) =>
      remove<SimpleOkV3>(`/api/v3/service-tokens/${encodeURIComponent(tokenId)}`),
    audit: (tenant, limit = 100, signal) => {
      const params = new URLSearchParams({ limit: String(limit) });
      return getJson<AuditListV3>(`/api/v3/audit/${encodeURIComponent(tenant)}?${params}`, signal);
    },
    personalSettings: (tenant, signal) =>
      getJson<SettingsListV3>(settingsPath(tenant, "personal"), signal),
    adminSettings: (tenant, signal) => getJson<SettingsListV3>(settingsPath(tenant, "admin"), signal),
    oidcConfig: (tenant, signal) =>
      getJson<OidcConfigViewV3>(`/api/v3/settings/${encodeURIComponent(tenant)}/identity/oidc`, signal),
    testOidcConnection: (tenant, idempotencyKey, signal) =>
      mutateWithHeaders<OidcConnectionTestResultV3>(
        "POST",
        `/api/v3/settings/${encodeURIComponent(tenant)}/identity/oidc/test`,
        undefined,
        { "Idempotency-Key": idempotencyKey },
        signal,
      ),
    putSetting: (tenant, scope, key, value) =>
      mutate<SettingViewV3>(
        "PUT",
        `${settingsPath(tenant, scope === "personal" ? "personal" : "admin")}/${encodeURIComponent(key)}`,
        { value },
      ),
    deleteSetting: (tenant, scope, key) =>
      remove<SimpleOkV3>(
        `${settingsPath(tenant, scope === "personal" ? "personal" : "admin")}/${encodeURIComponent(key)}`,
      ),
    providers: (tenant, signal) => getJson<ProviderListV3>(providerPath(tenant), signal),
    putProvider: (tenant, providerId, body, signal) =>
      mutateWithHeaders<ProviderViewV3>("PUT", providerPath(tenant, providerId), body, {}, signal),
    setDefaultProvider: (tenant, providerId, revision, signal) => mutateWithHeaders<ProviderViewV3>(
      "POST", `${providerPath(tenant, providerId)}/default`, {}, revision === undefined ? {} : { "If-Match": String(revision) }, signal),
    deleteProvider: (tenant, providerId, revision, signal) => mutateWithHeaders<SimpleOkV3>(
      "DELETE", providerPath(tenant, providerId), undefined, revision === undefined ? {} : { "If-Match": String(revision) }, signal),
    testProvider: (tenant, providerId, revision, signal) => mutateWithHeaders(
      "POST", `${providerPath(tenant, providerId)}/tests`, undefined, { "If-Match": String(revision) }, signal),
    modelConnections: (tenant, signal) => getJson(modelConnectionPath(tenant), signal),
    saveModelConnection: (tenant, body, existing, signal) => mutateWithHeaders(
      existing ? "PATCH" : "POST", modelConnectionPath(tenant, existing), body,
      existing ? { "If-Match": String(existing.revision) } : {}, signal),
    deleteModelConnection: (tenant, existing, signal) => mutateWithHeaders(
      "DELETE", modelConnectionPath(tenant, existing), undefined, { "If-Match": String(existing.revision) }, signal),
    setDefaultModelConnection: (tenant, existing, signal) => mutateWithHeaders("PUT", `${modelConnectionPath(tenant)}/default`,
      { connection_id: existing?.connection_id ?? null, revision: existing?.revision ?? null }, {}, signal),
    probeModelConnection: (tenant, existing, kind, signal) => mutateWithHeaders("POST",
      `${modelConnectionPath(tenant, existing)}/${kind === "models" ? "models" : "tests"}`,
      kind === "models" ? undefined : { kind }, { "If-Match": String(existing.revision) }, signal),
    modelOptions: (space, signal) => getJson(`${spacePath(space)}/model-options`, signal),
    mapLegacyRun: (body) => mutate<SimpleOkV3>("POST", "/api/v3/legacy-runs/mappings", body),
    legacyRuns: (space, signal) => getJson<LegacyMappingListV3>(`${spacePath(space)}/legacy-runs`, signal),
    legacyRun: (space, legacyRunId, signal) =>
      getJson<LegacyRunDetailV3>(legacyRunPath(space, legacyRunId), signal),
    legacyReport: (space, legacyRunId, signal) =>
      getJson<LegacyReportV3>(`${legacyRunPath(space, legacyRunId)}/report`, signal),
    legacyArtifacts: (space, legacyRunId, signal) =>
      getJson<LegacyArtifactListV3>(`${legacyRunPath(space, legacyRunId)}/artifacts`, signal),
    scopedArtifacts: (space, baseRunId, attempt = 1, signal) => {
      const params = new URLSearchParams({ attempt: String(attempt) });
      return getJson<ScopedArtifactListV3>(
        `${spacePath(space)}/runs/${encodeURIComponent(baseRunId)}/artifacts?${params}`,
        signal,
      );
    },
    downloadScoped: (space, baseRunId, artifact, attempt = 1, signal) =>
      download(
        `${spacePath(space)}/runs/${encodeURIComponent(baseRunId)}/artifacts/${encodeURIComponent(
          artifact.name,
        )}${artifactQuery(artifact, { attempt })}`,
        artifact.filename,
        signal,
      ),
    downloadLegacy: (space, legacyRunId, artifact, signal) =>
      download(
        `${legacyRunPath(space, legacyRunId)}/artifacts/${encodeURIComponent(artifact.name)}${artifactQuery(artifact)}`,
        artifact.filename,
        signal,
      ),
    downloadLegacyExport: (space, legacyRunId, version, signal) =>
      download(
        `${legacyRunPath(space, legacyRunId)}/export${artifactQuery({ version })}`,
        `${legacyRunId}-export.zip`,
        signal,
      ),
    submitJob: (space, body, idempotencyKey, signal) =>
      mutateWithHeaders<JobSubmitResponseV3>(
        "POST",
        `${spacePath(space)}/jobs`,
        body,
        idempotencyKey ? { "Idempotency-Key": idempotencyKey } : {},
        signal,
      ),
    jobs: (space, limit = 50, signal) => {
      const params = new URLSearchParams({ limit: String(limit) });
      return getJson<JobListV3>(`${spacePath(space)}/jobs?${params}`, signal);
    },
    job: (space, jobId, signal) =>
      getJson<JobViewV3>(`${spacePath(space)}/jobs/${encodeURIComponent(jobId)}`, signal),
    jobExecutions: (space, jobId, signal) =>
      getJson<ExecutionViewV3[]>(
        `${spacePath(space)}/jobs/${encodeURIComponent(jobId)}/executions`,
        signal,
      ),
    cancelJob: (space, jobId) =>
      mutate<JobCancelResponseV3>(
        "POST",
        `${spacePath(space)}/jobs/${encodeURIComponent(jobId)}/cancel`,
        {},
      ),
    runEventsPage: (space, runId, afterSeq = 0, limit = 200, signal) => {
      const params = new URLSearchParams({
        after_seq: String(afterSeq),
        limit: String(limit),
      });
      return getJson<RunEventPageV3>(
        `${spacePath(space)}/runs/${encodeURIComponent(runId)}/events/page?${params}`,
        signal,
      );
    },
    streamRunEvents: (space, runId, afterSeq, signal) =>
      stream(
        `${spacePath(space)}/runs/${encodeURIComponent(runId)}/events?after_seq=${afterSeq}`,
        signal,
      ),
    executionMetrics: (space, executionId, signal) =>
      getJson<ExecutionMetricsV3>(
        `${spacePath(space)}/executions/${encodeURIComponent(executionId)}/metrics`,
        signal,
      ),
    executionLogs: (space, executionId, signal) =>
      readText(
        `${spacePath(space)}/executions/${encodeURIComponent(executionId)}/logs`,
        signal,
      ),
    registryEntries: (query, signal) =>
      getJson<RegistryEntryListV3>(
        `/api/v3/registry/entries?${registryQuery(query)}`,
        signal,
      ),
    registryEntry: (query, signal) =>
      getJson<RegistryEntryViewV3>(
        `/api/v3/registry/entries/${encodeURIComponent(query.entry_id)}?${registryQuery(query)}`,
        signal,
      ),
    createRegistryEntry: (body) =>
      mutate<RegistryEntryViewV3>("POST", "/api/v3/registry/entries", body),
    addRegistryRevision: (entryId, body) =>
      mutate<RegistryEntryViewV3>(
        "POST",
        `/api/v3/registry/entries/${encodeURIComponent(entryId)}/revisions`,
        body,
      ),
    setRegistryStatus: (entryId, body) =>
      mutate<RegistryEntryViewV3>(
        "POST",
        `/api/v3/registry/entries/${encodeURIComponent(entryId)}/status`,
        body,
      ),
    reportRegistryHealth: (body) =>
      mutate<RegistryHealthViewV3>("POST", "/api/v3/registry/health", body),
    seedRegistry: (body) =>
      mutate<RegistrySeedResultV3>("POST", "/api/v3/registry/seed", body),
    routeTool: (body, signal) =>
      mutateWithHeaders<RouteDecisionViewV3>(
        "POST",
        "/api/v3/registry/candidates",
        body,
        {},
        signal,
      ),
    toolBindings: (space, runId, signal) =>
      getJson<ToolBindingListV3>(
        `${spacePath(space)}/runs/${encodeURIComponent(runId)}/tool-bindings`,
        signal,
      ),
    bindTool: (space, runId, body) =>
      mutate<ToolBindingCreatedV3>(
        "POST",
        `${spacePath(space)}/runs/${encodeURIComponent(runId)}/tool-bindings`,
        body,
      ),
    attachToolEvidence: (space, runId, bindingId, checksum) =>
      mutate<ToolBindingViewV3>(
        "POST",
        `${spacePath(space)}/runs/${encodeURIComponent(runId)}/tool-bindings/${encodeURIComponent(
          bindingId,
        )}/evidence`,
        { checksum },
      ),
    invalidateToolBindings: (space, runId, reason) =>
      mutate<SimpleOkV3>(
        "POST",
        `${spacePath(space)}/runs/${encodeURIComponent(runId)}/tool-bindings/invalidate`,
        { reason },
      ),
    canvasAdvice: (space, body, signal) =>
      mutateWithHeaders<CanvasAdvice>(
        "POST",
        `${spacePath(space)}/canvas/advice`,
        body,
        {},
        signal,
      ),
    canvas: (space, baseRunId, attempt = 1, signal) =>
      getJson<CanvasViewV3>(
        `${spacePath(space)}/runs/${encodeURIComponent(baseRunId)}/canvas?attempt=${attempt}`,
        signal,
      ),
    createCanvasProposal: (space, baseRunId, body, attempt = 1) =>
      mutate<CanvasProposalDetailViewV3>(
        "POST",
        `${spacePath(space)}/runs/${encodeURIComponent(
          baseRunId,
        )}/canvas/proposals?attempt=${attempt}`,
        body,
      ),
    canvasProposals: (space, baseRunId, limit = 50, signal) => {
      const params = new URLSearchParams({ limit: String(limit) });
      return getJson<CanvasProposalListV3>(
        `${spacePath(space)}/runs/${encodeURIComponent(baseRunId)}/canvas/proposals?${params}`,
        signal,
      );
    },
    canvasProposal: (space, baseRunId, proposalId, signal) =>
      getJson<CanvasProposalDetailViewV3>(
        `${spacePath(space)}/runs/${encodeURIComponent(baseRunId)}/canvas/proposals/${encodeURIComponent(
          proposalId,
        )}`,
        signal,
      ),
    confirmCanvasProposal: (space, baseRunId, proposalId, body) =>
      mutate<CanvasConfirmViewV3>(
        "POST",
        `${spacePath(space)}/runs/${encodeURIComponent(
          baseRunId,
        )}/canvas/proposals/${encodeURIComponent(proposalId)}/confirm`,
        body,
      ),
    canvasRerunPlan: (space, baseRunId, body, attempt = 1) =>
      mutate<CanvasPlanViewV3>(
        "POST",
        `${spacePath(space)}/runs/${encodeURIComponent(baseRunId)}/canvas/rerun-plan?attempt=${attempt}`,
        body,
      ),
    canvasFallback: (space, baseRunId, attempt = 1) =>
      mutate<CanvasPlanViewV3>(
        "POST",
        `${spacePath(space)}/runs/${encodeURIComponent(baseRunId)}/canvas/fallback?attempt=${attempt}`,
        {},
      ),
  };
}
