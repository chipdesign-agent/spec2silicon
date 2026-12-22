import type { DownloadedArtifactV3, ExecutionViewV3, JobViewV3, ResourceRequestV3, SpaceRefV3 } from "./enterprise";
import type { CanvasAdvice, CanvasAdviceModule, CanvasAdviceNet, CanvasAdvicePort, CanvasAdviceRequest } from "./canvasAdvice";
import type { RegionContext, PhysicalAttachment, PhysicalEvidenceCategory, PhysicalEvidenceSource, PhysicalRiskAdvice, PhysicalRiskEvidence } from "./physicalRisk";
import type { ImplementationRunSetup, OrfsRunSubmitBody, OrfsRunView } from "./orfs";
import { ORFS_DEF_PREVIEW_LIMIT, ORFS_DOWNLOAD_LIMIT, parseOrfsRun, parseOrfsRunList } from "./orfs";
import type { OrfsExperimentRequest, OrfsExperimentSummary, OrfsExperimentView } from "./orfsExperiments";
import type {
  ImplementationEnvironmentListView,
  ImplementationFlowListView,
} from "./implementation";
import { parseImplementationEnvironments, parseImplementationFlows } from "./implementation";
import { isRecord } from "./shared";

/** 画布块：与 advice 同形，另加 io 块的顶层方向（生成时必须显式给出）。 */
export interface DiagramBlock extends CanvasAdviceModule {
  io_direction?: "input" | "output" | null;
}

export interface DiagramGenerationRequest {
  design_key: string;
  top_module: string;
  requirement: string;
  blocks: DiagramBlock[];
  nets: CanvasAdviceNet[];
}

export interface DiagramCandidateFile {
  path: string;
  role: "source" | "header";
  text: string;
}

/** 候选源码 + 可判定的接口检查；不含任何执行证据。 */
export interface DiagramGeneration {
  generated: true;
  design_key: string;
  top_module: string;
  files: DiagramCandidateFile[];
  ports: CanvasAdvicePort[];
  checks: string[];
  warnings: string[];
  rationale: string;
  provenance: string;
  model: string | null;
  mode: string;
  spec_source: "registry" | "requirement";
  spec_digest: string | null;
  attempts: number;
  disclaimer: string;
}

export interface DiagramSketch {
  generated: true;
  design_key: string;
  top_module: string;
  summary: string;
  assumptions: string[];
  blocks: DiagramBlock[];
  nets: CanvasAdviceNet[];
  provenance: string;
  model: string | null;
  mode: string;
  spec_source: "registry" | "requirement";
  spec_digest: string | null;
  disclaimer: string;
}

export interface DiagramSketchContext {
  blocks: Array<DiagramBlock & {
    note?: string;
    gate?: "and" | "or" | "not" | "xor" | "nand" | "nor";
  }>;
  nets: CanvasAdviceNet[];
}

export interface DesignSummary {
  design_id: string;
  design_key: string;
  display_name: string;
  head_revision_id: string | null;
  head_seq: number;
  draft_version: number;
}

export interface DesignDetail extends DesignSummary {
  top_module: string;
  head: RevisionSummary | null;
}

export interface DraftFile {
  path: string;
  role: "source" | "header";
  text: string;
}

export interface DesignDraft {
  schema: 3;
  design_id: string;
  base_revision_id: string | null;
  top_module: string;
  entry_file: string;
  files: DraftFile[];
  include_dirs: string[];
  parameters: Record<string, number>;
  declared_ports?: readonly unknown[] | null;
  constraints?: readonly unknown[];
  diagram?: Record<string, unknown> | null;
  design_configuration: { verification_package: string; synthesis?: unknown; formal?: unknown };
  toolchain?: Record<string, unknown> | null;
}

interface DraftView {
  version: number;
  checksum: string | null;
  draft: DesignDraft | null;
}

export interface RevisionSummary {
  design_revision_id: string;
  seq: number;
  top_module: string;
  verification_package: string;
  snapshot_hash: string;
  restored_from: string | null;
  message: string;
}

interface RevisionDetail {
  revision: RevisionSummary;
  manifest_checksum: string;
  parameters: Record<string, number>;
  constraints: { name: string; kind: string; digest: string }[];
  compile_order: string[];
}

export const ACTIVE_RUNS: ReadonlySet<string> = new Set(["QUEUED", "RUNNING", "CANCELING"]);

/**
 * 报告索引的一行；全部字段来自数据库登记的权威指针，服务端不解析清单正文。
 * 与 `GET …/reports` 的 `ReportItemView` 一一对应。
 */
export interface ReportItem {
  run_id: string;
  state: string;
  design_id: string;
  design_revision_id: string;
  workflow_id: string;
  workflow_version: number;
  manifest_version: number;
  manifest_checksum: string;
  created_at: string;
  finished_at: string | null;
  published_at: string | null;
  verification_plan_version: number | null;
}

export interface ReportFilters {
  states: readonly string[];
  design_id: string | null;
  workflow_id: string | null;
  query: string | null;
  order: string;
  limit: number;
}

/** 服务端翻页：过滤命中总量与游标分开，`total` 只反映过滤命中。 */
export interface ReportPage {
  items: ReportItem[];
  next_cursor: string | null;
  has_more: boolean;
  count: number | null;
  total: number;
  filters: ReportFilters;
}

export interface ReportQuery {
  states?: readonly string[];
  design_id?: string | null;
  workflow_id?: string | null;
  q?: string | null;
  order?: "newest" | "oldest";
  limit?: number;
  cursor?: string | null;
}

/**
 * 子资源引用的来源。客户端可以凭 stage_id + name 走既有下载端点复核同一份字节，
 * 因此这里的数字与下载件天然同源，不是第二份账。
 */
export interface ReportArtifactSource {
  stage_id: string; name: string; filename: string; checksum: string;
  size_bytes: number; attempt_id: string; fence: number;
}

export interface ReportStageView {
  stage_id: string; state: string; reason: string | null; outcome: string | null;
  native_kind: string | null; summary: string | null; metrics: Record<string, number>;
  artifacts: ReportArtifactSource[];
}

/** 可用性口径：NOT_SUPPORTED 是「有产物但服务端没有可复核的解析器」，不是失败。 */
export type ReportAvailability = "AVAILABLE" | "NOT_PUBLISHED" | "NOT_SUPPORTED";

export interface ReportSubResourcePresence {
  kind: string; availability: ReportAvailability; reason: string | null; payload?: null;
}

export interface ReportDetail {
  head: {
    run_id: string; version: number; checksum: string; size_bytes: number;
    published_state: string; current_state: string;
  };
  design_id: string; design_revision_id: string; snapshot_hash: string;
  binding_checksum: string; workflow_sha256: string; runtime_profile: string;
  runtime_profile_version: number; top_module: string | null;
  stages: ReportStageView[];
  subresources: ReportSubResourcePresence[];
}

export interface TestcaseRowView {
  suite: string; classname: string; name: string;
  status: "PASSED" | "FAILED" | "ERROR" | "SKIPPED";
  seconds: number | null; message_head: string;
}

export interface TestcasePayload {
  rows: TestcaseRowView[]; counts: { tests: number; failures: number; skipped: number };
  expected_tests: number; verdict: "PASS" | "FAIL" | "UNKNOWN"; consistent: boolean;
  source: ReportArtifactSource;
}

export interface FormalPayload {
  stage_id: string; verdict: "PASS" | "FAIL" | "UNKNOWN"; metrics: Record<string, number>;
  native_status: "PASS" | "FAIL" | "UNKNOWN" | "ERROR"; mode: "bmc";
  signoff: false; simulation_pass: false; evidence: ReportArtifactSource[];
}

export interface SynthesisPayload {
  stage_id: string; verdict: "PASS" | "FAIL" | "UNKNOWN"; cells: number;
  cell_types: Record<string, number>; top_module: string | null;
  signoff: false; simulation_pass: false; evidence: ReportArtifactSource[];
}

export interface GateNetlistSlice {
  status: "ready" | "scope_missing" | "target_missing";
  module: string | null;
  flattened: boolean;
  total: number;
  rows: { name: string; type: string; pin_count: number; pins: {
    pin: string; direction: "input" | "output" | "inout" | "—"; width: number;
    lanes: (number | "0" | "1" | "x" | "z")[];
  }[] }[];
}

interface NetlistSlicePayload {
  source: ReportArtifactSource;
  slice: GateNetlistSlice;
}

export interface WaveformSignalView {
  symbol: string; name: string; path: string; kind: string; width: number | null;
  array_range: string | null; initial: string | null; changes: number;
}

export interface WaveformIndexPayload {
  stage_id: string; signals: WaveformSignalView[]; change_count: number;
  first_time: number | null; last_time: number | null; timescale: string | null;
  time_unit_fs: number | null; signals_truncated: boolean; never_changed: string[];
  source: ReportArtifactSource;
}

export interface WaveformPointView {
  time: number; symbol: string; value: string; radix: "single" | "binary" | "real";
}

export interface WaveformSampleView {
  symbol: string; value: string | null; radix: "single" | "binary" | "real" | null;
  last_time: number | null; source: "stream" | "header" | "unknown";
}

export interface WaveformWindowPayload {
  stage_id: string; start_time: number; end_time: number; points: WaveformPointView[];
  total_points: number; truncated: boolean; starts: WaveformSampleView[];
  source: ReportArtifactSource;
}

/** 服务端信封：不可用时只有 reason，绝不返回空 payload 冒充成功。 */
export interface ReportSubResource<T> {
  kind: string; availability: ReportAvailability; reason: string | null; payload: T | null;
}

export interface ReportComparisonView {
  schema_version: 1; kind: "server_manifest_comparison";
  sources: { run_id: string; version: number; checksum: string }[];
  rows: { field: string; left: string | null; right: string | null;
    relation: "SAME" | "DIFFERENT" | "MISSING" }[];
  comparability_certified: false; regression_verdict: null;
}

export interface ReportEvidenceQuery {
  version?: number | null;
  stage_id?: string | null;
}

export interface WaveformWindowQuery extends ReportEvidenceQuery {
  start_time: number;
  end_time: number;
  signals?: readonly string[];
  max_points?: number;
}

export type VerificationTaskStatus = "open" | "archived";

export interface VerificationPlanBody {
  profile: string;
  profile_version: number;
  resources: ResourceRequestV3;
  top_module: string | null;
  accept_clamp: boolean;
}

export interface VerificationPlanVersion extends VerificationPlanBody {
  plan_version_id: string;
  task_id: string;
  version: number;
  checksum: string;
  message: string;
  created_by: string;
  created_at: string;
}

export interface VerificationTaskView {
  task_id: string;
  design_id: string;
  task_key: string;
  name: string;
  description: string;
  status: VerificationTaskStatus;
  version: number;
  checksum: string;
  created_by: string;
  created_at: string;
  updated_by: string;
  updated_at: string;
  latest_plan_version_id: string | null;
  latest_plan_version: number | null;
  run_count: number;
  latest_run_id: string | null;
  latest_run_state: string | null;
  latest_run_href: string | null;
}

export interface VerificationTaskPage {
  items: VerificationTaskView[];
  total: number;
  next_cursor: string | null;
  has_more: boolean;
  complete: boolean;
  filters: { design_id: string | null; include_archived: boolean; limit: number };
}

export interface VerificationTaskQuery {
  design_id?: string | null;
  include_archived?: boolean;
  limit?: number;
  cursor?: string | null;
}

export interface VerificationTaskCreateRequest {
  task_key: string;
  name: string;
  description: string;
  initial_plan?: VerificationPlanBody;
  initial_message?: string;
}

export interface VerificationTaskUpdateRequest {
  name: string;
  description: string;
  status: VerificationTaskStatus;
}

export interface VerificationPlanCreateRequest extends VerificationPlanBody {
  message: string;
}

export interface LogicalRunView {
  run_id: string;
  scope: SpaceRefV3;
  design_id: string;
  design_revision_id: string;
  snapshot_hash: string;
  binding_checksum: string;
  workflow_id: string;
  workflow_version: number;
  workflow_sha256: string;
  spec: {
    runtime_profile: string;
    runtime_profile_version: number;
    requested_resources: ResourceRequestV3;
    approved_resources: ResourceRequestV3;
  };
  state: string;
  generation: number;
  created_at: string;
  manifest: { filename: string; checksum: string; version: number } | null;
  finished_at: string | null;
  cancel_requested_at?: string | null;
  verification_task_id?: string | null;
  verification_plan_version_id?: string | null;
  verification_plan_version?: number | null;
  verification_plan_checksum?: string | null;
}

export interface DesignTimelineRunView {
  run_id: string;
  run_kind: "verification" | "implementation";
  design_id: string;
  design_revision_id: string;
  state: string;
  flow: string;
  runtime_profile: string | null;
  platform: string | null;
  created_at: string;
  finished_at: string | null;
  result_available: boolean;
}

export interface DesignTimelinePage {
  items: DesignTimelineRunView[];
  next_cursor: string | null;
  has_more: boolean;
  count: number | null;
  total: number;
  complete: boolean;
  filters: { states: string[]; query: string | null; order: "newest" | "oldest"; limit: number };
}

export interface DesignTimelineQuery {
  states?: readonly string[];
  q?: string;
  order?: "newest" | "oldest";
  limit?: number;
  cursor?: string;
}

export interface RepairArtifactRef {
  run_id: string; name: string; filename: string; checksum: string; version: number; size_bytes: number;
}

/** 服务端支持的 Run 过滤条件；没有任何浏览器端才做得到的排序。 */
export interface RunQuery {
  states?: readonly string[];
  design_id?: string | null;
  workflow_id?: string | null;
  q?: string | null;
  order?: "newest" | "oldest";
  limit?: number;
  cursor?: string | null;
}

export interface RunFilterEcho {
  states: readonly string[];
  design_id: string | null;
  workflow_id: string | null;
  query: string | null;
  order: string;
  limit: number;
}

/**
 * 服务端 Run 索引的一页。`total` 是过滤命中的总量，与加载页数无关；
 * `complete` 表示本页是否已覆盖全部命中行——服务端没有配置游标密钥时
 * `has_more` 恒为 false，只有 `complete` 能区分「真的到底」与「被截断」。
 */
export interface RunPage {
  items: LogicalRunView[];
  next_cursor: string | null;
  has_more: boolean;
  count: number | null;
  total: number;
  filters: RunFilterEcho;
  complete: boolean;
}

/**
 * 一条持久通知：与状态变更同事务落库的事件行的只读投影。
 * 与 `GET …/notifications` 的 `NotificationView` 一一对应；`payload` 已经是
 * 服务端脱敏后的正文，前端原样展示，不解释其业务含义、不推断结论。
 */
export interface NotificationEntry {
  event_id: number;
  run_id: string;
  seq: number;
  kind: string;
  job_id: string | null;
  created_at: string;
  payload: Record<string, unknown>;
}

export interface NotificationFilters {
  kinds: readonly string[];
  run_id: string | null;
  limit: number;
}

/**
 * 服务端通知流的一页，口径与 `RunPage` 完全一致：`total` 只反映过滤命中，
 * `complete` 才能区分「真的到底」与「服务端没配游标密钥而被截断」。
 * `available_kinds` 是下拉框的数据源，`retention_days` 说明这不是完整历史归档。
 */
export interface NotificationPage {
  items: NotificationEntry[];
  next_cursor: string | null;
  has_more: boolean;
  count: number | null;
  total: number;
  filters: NotificationFilters;
  available_kinds: readonly string[];
  retention_days: number;
  complete: boolean;
}

export interface NotificationQuery {
  kinds?: readonly string[];
  run_id?: string | null;
  limit?: number;
  cursor?: string | null;
}

export interface TaskResourceUsage { concurrent: number; cpus: number; memory_mib: number }
export interface ComputeEnvironment {
  environment_id: string; name: string; version: number; status: string;
  runtime: string; scheduler: string; via_ssh: boolean; queue: string | null;
  cpus: number; memory_mib: number; tools: string[]; license_feature: string | null;
  stages: string[]; wall_minutes: number; shared_storage: boolean;
  desktop: string | null; desktop_url: string | null;
}
export interface TaskRuntimeSample {
  execution_id: string; stage: string; sampled_at: string; cpu_percent: number | null;
  memory_used_mib: number | null; memory_limit_mib: number | null;
  run_id?: string | null; origin?: "orfs" | "managed" | null;
  risk?: "normal" | "watch" | "warning" | "high" | "critical" | null;
  seconds_to_limit?: number | null; remaining_s?: number | null; memory_peak_mib?: number | null;
  available_mib?: number | null; reserve_mib?: number | null;
  swap_mib?: number | null; pressure_pct?: number | null; limit_hits?: number | null; oom_kills?: number | null;
  cause?: "oom" | "timeout" | "interrupted" | "host_memory_low" | null;
}
export interface TaskResourceStatus {
  live_worker_sessions?: number;
  source: "scheduler_leases";
  observed_at: string;
  workspace_allocated: TaskResourceUsage;
  hosts: { host_id: string; capacity_cpus: number; capacity_memory_mib: number;
    workspace_allocated: TaskResourceUsage }[];
  runtime_samples: TaskRuntimeSample[];
  recent_issues?: TaskRuntimeSample[];
  runtime_metrics_available: boolean;
}

export interface PatchProposalView {
  schema_version: number; proposal_id: string; run_id: string; design_id: string; stage_id: string;
  base_revision_id: string; base_pin_sha256: string; agent_config_digest: string;
  state: "proposed" | "approved" | "rejected" | "canceled" | "expired" | "invalidated";
  decision_version: number; generation: number; llm_calls: number; created_by: string; created_at: string;
  files: { path: string; role: "rtl"; base_checksum: string; proposed_checksum: string;
    additions: number; deletions: number; diff_ref: RepairArtifactRef }[];
  protected_inputs: { path: string; role: string; checksum: string }[];
  patch_ref: RepairArtifactRef; trace_ref: RepairArtifactRef | null;
}

export interface PatchDecisionView {
  decision_id: string; proposal_id: string; run_id: string; action: "approve" | "reject";
  expected_version: number; applied_version: number; outcome: "applied" | "refused";
  reason_code: string; actor: string; comment: string; occurred_at: string;
}

export interface RunLineageView {
  lineage_id: string; parent_run_id: string; child_run_id: string; proposal_id: string;
  parent_revision_id: string; new_revision_id: string; plan_version_id: string; generation: number;
}

export interface PatchEntryView {
  proposal: PatchProposalView; decisions: PatchDecisionView[]; lineage: RunLineageView | null;
  approval_deadline: string; proposal_checksum: string; protected_checksum: string;
}

export interface DebugExecutionView {
  run_id: string; stage_id: string; status: "QUEUED" | "RUNNING" | "PROPOSED" | "EXHAUSTED" | "BLOCKED" | "CANCELED";
  calls: number; call_limit: number; manifest_version: number; reason: string; proposal_id: string | null;
  model: { mode: "live" | "record" | "replay"; model: string; provider_id: string | null;
    provider_revision: number | null; config_digest: string };
  checkpoint: { phase: string; feedback: string };
}

export interface AgentTraceView {
  run_id: string; entries: PatchEntryView[]; debug: DebugExecutionView | null; parent: RunLineageView | null;
}

export interface ReverifyReceiptView {
  parent_run_id: string; child_run_id: string; proposal_id: string; new_revision_id: string;
  plan_version_id: string; generation: number; reused_existing: boolean;
}

const EVIDENCE_STAGE_PATTERN = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$/;

/** 只读证据查询串：空值一律省略，不向服务端发 `version=` 这种歧义参数。 */
function evidenceParams(query: ReportEvidenceQuery): string {
  const params = new URLSearchParams();
  if (query.version) params.set("version", String(query.version));
  if (query.stage_id && EVIDENCE_STAGE_PATTERN.test(query.stage_id)) params.set("stage_id", query.stage_id);
  const text = params.toString();
  return text ? `?${text}` : "";
}

function repairValue(ok: unknown): asserts ok {
  if (!ok) throw new Error("Invalid repair identity or unsupported proposal schema.");
}

/** 审批元数据必须先核对身份与完整形状；错误数据不能使写操作可用。 */
export function parseAgentTrace(value: unknown, runId: string): AgentTraceView {
  const id = (v: unknown) => typeof v === "string" && /^[a-f0-9]{32}$/.test(v);
  const digest = (v: unknown) => typeof v === "string" && /^sha256:[a-f0-9]{64}$/.test(v);
  const uint = (v: unknown) => typeof v === "number" && Number.isSafeInteger(v) && v >= 0;
  const text = (v: unknown) => typeof v === "string";
  const generation = (v: unknown) => uint(v) && Number(v) >= 1 && Number(v) <= 3;
  const date = (v: unknown) => text(v) && Number.isFinite(Date.parse(v as string));
  const path = (v: unknown) => typeof v === "string" && v.length <= 240
    && /^[A-Za-z0-9_.\-][A-Za-z0-9_.\-/]*$/.test(v) && v.split("/").every((part) => part && ![".", ".."].includes(part));
  function ref(v: unknown) {
    repairValue(isRecord(v) && v.run_id === runId && text(v.name) && text(v.filename)
      && digest(v.checksum) && uint(v.version) && Number(v.version) > 0 && uint(v.size_bytes));
  }
  function lineage(v: unknown) {
    repairValue(isRecord(v) && id(v.lineage_id) && id(v.parent_run_id) && id(v.child_run_id)
      && v.parent_run_id !== v.child_run_id && id(v.proposal_id) && id(v.parent_revision_id)
      && id(v.new_revision_id) && v.new_revision_id !== v.parent_revision_id && id(v.plan_version_id) && generation(v.generation));
  }
  repairValue(isRecord(value) && value.run_id === runId && Array.isArray(value.entries) && value.entries.length <= 64);
  const proposals = new Set<string>();
  for (const entry of value.entries) {
    repairValue(isRecord(entry) && isRecord(entry.proposal) && Array.isArray(entry.decisions)
      && date(entry.approval_deadline) && digest(entry.proposal_checksum) && digest(entry.protected_checksum));
    const p = entry.proposal;
    repairValue(p.schema_version === 1 && p.run_id === runId && id(p.proposal_id) && id(p.design_id)
      && id(p.base_revision_id) && text(p.stage_id) && digest(p.base_pin_sha256) && digest(p.agent_config_digest)
      && typeof p.state === "string" && ["proposed", "approved", "rejected", "canceled", "expired", "invalidated"].includes(p.state)
      && uint(p.decision_version) && generation(p.generation) && uint(p.llm_calls) && Number(p.llm_calls) <= 64
      && date(p.created_at) && text(p.created_by)
      && Array.isArray(p.files) && p.files.length > 0 && p.files.length <= 32
      && Array.isArray(p.protected_inputs) && p.protected_inputs.length > 0 && p.protected_inputs.length <= 64);
    repairValue(!proposals.has(p.proposal_id as string)); proposals.add(p.proposal_id as string);
    const paths = new Set<string>();
    for (const file of p.files) {
      repairValue(isRecord(file) && path(file.path) && file.role === "rtl" && digest(file.base_checksum)
        && digest(file.proposed_checksum) && file.base_checksum !== file.proposed_checksum
        && uint(file.additions) && uint(file.deletions) && !paths.has(file.path as string));
      paths.add(file.path as string); ref(file.diff_ref);
    }
    const protectedPaths = new Set<string>();
    for (const input of p.protected_inputs) {
      repairValue(isRecord(input) && path(input.path) && text(input.role)
        && ["test", "reference_model", "assertion", "constraint", "verification_config"].includes(String(input.role))
        && digest(input.checksum) && !paths.has(input.path as string) && !protectedPaths.has(input.path as string));
      protectedPaths.add(input.path as string);
    }
    repairValue(p.protected_inputs.some((input) => input.role === "test" || input.role === "reference_model"));
    ref(p.patch_ref); if (p.trace_ref !== null) ref(p.trace_ref);
    for (const decision of entry.decisions) repairValue(isRecord(decision) && id(decision.decision_id)
      && decision.run_id === runId && decision.proposal_id === p.proposal_id && ["approve", "reject"].includes(String(decision.action))
      && ["applied", "refused"].includes(String(decision.outcome)) && uint(decision.expected_version) && uint(decision.applied_version)
      && text(decision.reason_code) && text(decision.actor) && text(decision.comment) && date(decision.occurred_at));
    if (entry.lineage !== null) {
      lineage(entry.lineage);
      repairValue(isRecord(entry.lineage) && entry.lineage.parent_run_id === runId && entry.lineage.proposal_id === p.proposal_id
        && entry.lineage.parent_revision_id === p.base_revision_id);
    }
  }
  if (value.parent !== null) { lineage(value.parent); repairValue(isRecord(value.parent) && value.parent.child_run_id === runId); }
  if (value.debug !== null) {
    const d = value.debug;
    repairValue(isRecord(d) && d.run_id === runId && text(d.stage_id) && text(d.reason) && uint(d.calls) && uint(d.call_limit)
      && Number(d.call_limit) >= 1 && Number(d.call_limit) <= 64 && Number(d.calls) <= Number(d.call_limit)
      && uint(d.manifest_version) && Number(d.manifest_version) > 0 && (d.proposal_id === null || id(d.proposal_id))
      && ["QUEUED", "RUNNING", "PROPOSED", "EXHAUSTED", "BLOCKED", "CANCELED"].includes(String(d.status))
      && isRecord(d.model) && ["live", "record", "replay"].includes(String(d.model.mode)) && text(d.model.model)
      && (d.model.provider_id === null || text(d.model.provider_id))
      && (d.model.provider_revision === null || (uint(d.model.provider_revision) && Number(d.model.provider_revision) >= 1))
      && digest(d.model.config_digest) && isRecord(d.checkpoint)
      && ["collect", "infer", "apply", "register", "done"].includes(String(d.checkpoint.phase)) && text(d.checkpoint.feedback));
  }
  return value as unknown as AgentTraceView;
}

interface StageView {
  stage_id: string;
  kind: string;
  state: string;
  reason: string | null;
  job_id: string | null;
}

export interface WorkflowProfile {
  workflow_id: string;
  version: number;
  stages: { stage_id: string; kind: string }[];
  edges: { upstream_id: string; output_name: string; downstream_id: string; input_name: string; required: boolean }[];
}

interface Overview {
  designs: number;
  revisions: number;
  runs: number;
  active_runs: number;
  confirmed_passed: number;
  confirmed_failed: number;
  success_rate: number | null;
  in_progress: LogicalRunView[];
  recent_failures: LogicalRunView[];
  recent_results: LogicalRunView[];
}

export interface RunSubmission {
  design_revision_id: string;
  profile: string;
  profile_version: number;
  top_module: string | null;
  resources: ResourceRequestV3;
  accept_clamp: boolean;
  verification_task_id?: string;
  verification_plan_version_id?: string;
}

interface AttemptView {
  attempt_id: string;
  attempt: number;
  state: string;
  outcome: string | null;
  reason: string;
  historical: boolean;
}

interface RunJob {
  job: JobViewV3;
  attempts: AttemptView[];
  containers: ExecutionViewV3[];
}

export interface RemoteLedgerReceipt {
  seq: number;
  kind: "submit" | "query" | "cancel" | "collect" | "recover";
  outcome: string;
  occurred_at: string;
  detail: string;
  request_digest: string;
  response_digest: string;
  evidence_digest: string | null;
  tool: { name: string; version: string; adapter: string; parser: string } | null;
}

export interface RemoteLedgerExecution {
  execution_id: string;
  run_id: string;
  stage_id: string;
  attempt_id: string;
  provider_version_id: string;
  state: string;
  outcome_code: string | null;
  remote_job_suffix: string | null;
  identity: { design: string; top: string; entry_file: string; timeout_s: number; expected_tests: number | null };
  idempotency_key_sha256: string;
  input_digest: string;
  attempt_identity: string;
  result_digest: string | null;
  fencing_token: number;
  submitted_at: string;
  updated_at: string;
  finished_at: string | null;
  lease: { state: string; fencing_token: number; heartbeat_at: string; expires_at: string; released_at: string | null } | null;
  receipts: RemoteLedgerReceipt[];
}

export interface RemoteExecutionLedger {
  run_id: string;
  observed_at: string;
  items: RemoteLedgerExecution[];
}

interface ToolCall {
  ordinal: number;
  command_key: string;
  container_execution_id: string;
  image_id: string;
  exit_code: number;
  duration_s: number;
  timed_out: boolean;
}

interface RegressionBatch {
  batch_id: string;
  suite: { suite_id: string; version: number };
  runs: Record<string, string>;
}

export interface BaselineKey { baseline_id: string; version: number }
export type ComparisonAxis = "revision" | "toolchain" | "runtime" | "parameters";

interface Transport {
  getJson<T>(path: string, signal?: AbortSignal): Promise<T>;
  mutateWithHeaders<T>(method: string, path: string, body: unknown, extra: Record<string, string>, signal?: AbortSignal): Promise<T>;
  download(path: string, name: string, signal?: AbortSignal, maxBytes?: number): Promise<DownloadedArtifactV3>;
  uploadFile?(path: string, file: File, signal?: AbortSignal): Promise<PhysicalAttachment>;
}

/** 同一会话传输层，所有统一入口都固定在显式 workspace 内。 */
export function bindWorkspace(transport: Transport, scope: SpaceRefV3) {
  const e = encodeURIComponent;
  const root = `/api/v3/workspaces/${[scope.tenant, scope.project, scope.workspace].map(e).join("/")}`;
  const design = (id: string) => `${root}/designs/${e(id)}`;
  const revision = (id: string, rev: string) => `${design(id)}/revisions/${e(rev)}`;
  const run = (id: string) => `${root}/runs/${e(id)}`;
  const report = (id: string) => `${root}/reports/${e(id)}`;
  const job = (id: string, jobId: string) => `${run(id)}/jobs/${e(jobId)}`;
  const manifest = (id: string, version: number) => `${run(id)}/manifests/${version}`;
  const reg = `${root}/regression`;
  // ORFS 端点是 implementation 级（不在 workspace 根下），scope 只能显式带在查询串里。
  const orfsRoot = "/api/v3/implementation/orfs-runs";
  const orfsQuery = (extra: string[] = []) => [
    `tenant=${e(scope.tenant)}`, `project=${e(scope.project)}`, `workspace=${e(scope.workspace)}`, ...extra,
  ].join("&");
  const batch = (id: string) => `${reg}/batches/${e(id)}`;
  const sample = (id: string, caseId: string, version: number) => `${batch(id)}/cases/${e(caseId)}/results/${version}`;
  const { getJson, mutateWithHeaders: write, download } = transport;
  return {
    collaboration: (id:string, body?:Record<string,unknown>) => {
      const url = design(id)+"/collaboration";
      type State = import("../components/DesignCollaboration").CollaborationState;
      return body ? write<State>("POST",url,body,{}) : getJson<State>(url);
    },
    physicalRisk: (designId: string, runId: string, signal?: AbortSignal) =>
      getJson<PhysicalRiskEvidence>(`${design(designId)}/physical-runs/${e(runId)}/risk-review`, signal),
    physicalRiskAdvice: (designId: string, runId: string, question: string, includeRtl: boolean, signal?: AbortSignal, includeReports = false,
      review?: {intent: "explain" | "change"; region_context: RegionContext | null}) =>
      write<PhysicalRiskAdvice>("POST", `${design(designId)}/physical-runs/${e(runId)}/risk-review`,
        { question, include_rtl: includeRtl, include_reports: includeReports, ...review }, {}, signal),
    commitPhysicalRtl: (designId: string, runId: string, preview: import('./physicalRisk').RtlPreview) =>
      write<{revision_id:string; parent_revision_id:string}>('POST', `${design(designId)}/physical-runs/${e(runId)}/risk-review/revision`,
        {confirmed:true, preview}, {}),
    manualPlacement: (designId: string, runId: string, region: RegionContext['region'], placement: import('./physicalRisk').Placement, signal: AbortSignal) =>
      write<PhysicalRiskAdvice>('POST', `${design(designId)}/physical-runs/${e(runId)}/risk-review`,
        {intent:'manual', region, placement}, {}, signal),
    manualPhysicalTrial: (designId: string, runId: string, region: RegionContext["region"], delta: number, signal: AbortSignal) =>
      write<PhysicalRiskAdvice>("POST", `${design(designId)}/physical-runs/${e(runId)}/risk-review`,
        { intent: "manual", region, utilization_delta: delta }, {}, signal),
    physicalAttachments: (designId: string, runId: string, signal?: AbortSignal) =>
      getJson<PhysicalAttachment[]>(`${design(designId)}/physical-runs/${e(runId)}/risk-review/evidence`, signal),
    uploadPhysicalAttachment: (designId: string, runId: string, file: File, category: PhysicalEvidenceCategory,
      source: PhysicalEvidenceSource, conditions: string, signal?: AbortSignal) => {
      if (!transport.uploadFile) return Promise.reject(new Error("File upload is unavailable."));
      const query = new URLSearchParams({ category, source, filename: file.name, conditions });
      return transport.uploadFile(`${design(designId)}/physical-runs/${e(runId)}/risk-review/evidence?${query}`, file, signal);
    },
    downloadPhysicalAttachment: (designId: string, runId: string, id: string, name: string, signal?: AbortSignal) =>
      download(`${design(designId)}/physical-runs/${e(runId)}/risk-review/evidence/${e(id)}`, name, signal, 12 * 1024 * 1024),
    canvasAdvice: (body: CanvasAdviceRequest, signal?: AbortSignal) =>
      write<CanvasAdvice>("POST", `${root}/canvas/advice`, body, {}, signal),
    canvasRunAdvice: (designId: string, runId: string, body: CanvasAdviceRequest) =>
      write<CanvasAdvice>("POST", `${design(designId)}/runs/${e(runId)}/ai-review`, body, {}),
    overview: (signal?: AbortSignal) => getJson<Overview>(`${root}/overview`, signal),
    designs: (signal?: AbortSignal) => getJson<{ items: DesignSummary[] }>(`${root}/designs?limit=100`, signal),
    createDesign: (body: { design_key: string; display_name: string; top_module: string }) =>
      write<DesignDetail>("POST", `${root}/designs`, body, {}),
    design: (id: string, signal?: AbortSignal) => getJson<DesignDetail>(design(id), signal),
    generate: (id: string, body: DiagramGenerationRequest) =>
      write<DiagramGeneration>("POST", `${design(id)}/generate`, body, {}),
    sketchDiagram: (id: string, requirement: string, current_diagram?: DiagramSketchContext) =>
      write<DiagramSketch>("POST", `${design(id)}/diagram-sketch`, {
        requirement,
        ...(current_diagram === undefined ? {} : { current_diagram }),
      }, {}),
    draft: (id: string, signal?: AbortSignal) => getJson<DraftView>(`${design(id)}/draft`, signal),
    saveDraft: (id: string, version: number, body: DesignDraft) =>
      write<DraftView>("PUT", `${design(id)}/draft`, body, { "If-Match": String(version) }),
    commit: (id: string, version: number, message: string) => write<{ design_revision_id: string; created: boolean }>(
      "POST", `${design(id)}/revisions`, { expected_draft_version: version, message }, {},
    ),
    revisions: (id: string, cursor?: number | null, signal?: AbortSignal) => getJson<{
      items: RevisionSummary[]; next_before_seq: number | null;
    }>(`${design(id)}/revisions${cursor == null ? "" : `?before_seq=${cursor}`}`, signal),
    revision: (id: string, rev: string, signal?: AbortSignal) => getJson<RevisionDetail>(revision(id, rev), signal),
    revisionDiff: (id: string, left: string, right: string, signal?: AbortSignal) =>
      getJson<unknown>(`${revision(id, left)}/diff/${e(right)}`, signal),
    restoreCommit: (id: string, rev: string, version: number, message: string, key: string) =>
      write<{ design_revision_id: string; created: boolean }>("POST", `${revision(id, rev)}/restore-commit`,
        { expected_draft_version: version, message, confirmation: true }, { "Idempotency-Key": key }),
    profiles: (signal?: AbortSignal) => getJson<{ items: WorkflowProfile[]; default_resources: ResourceRequestV3 }>(
      `${root}/workflow-profiles`, signal,
    ),
    taskResources: (signal?: AbortSignal) => getJson<TaskResourceStatus>(`${root}/task-resources`, signal),
    computeEnvironments: (signal?: AbortSignal) => getJson<ComputeEnvironment[]>(`${root}/compute-environments`, signal),
    tasks: (id: string, includeArchived = false, signal?: AbortSignal) => getJson<{ items: VerificationTaskView[]; total: number }>(
      `${design(id)}/tasks?limit=100${includeArchived ? "&include_archived=true" : ""}`, signal,
    ),
    workspaceTasks: (query: VerificationTaskQuery = {}, signal?: AbortSignal) => {
      const params = new URLSearchParams();
      if (query.design_id) params.set("design_id", query.design_id);
      if (query.include_archived) params.set("include_archived", "true");
      params.set("limit", String(query.limit ?? 50));
      if (query.cursor) params.set("cursor", query.cursor);
      return getJson<VerificationTaskPage>(`${root}/tasks?${params}`, signal);
    },
    createTask: (id: string, body: VerificationTaskCreateRequest, key?: string) =>
      write<{ task: VerificationTaskView; initial_plan: VerificationPlanVersion | null }>(
        "POST", `${design(id)}/tasks`, body, key ? { "Idempotency-Key": key } : {},
      ),
    task: (id: string, taskId: string, signal?: AbortSignal) =>
      getJson<VerificationTaskView>(`${design(id)}/tasks/${e(taskId)}`, signal),
    updateTask: (id: string, taskId: string, version: number, body: VerificationTaskUpdateRequest) =>
      write<VerificationTaskView>("PATCH", `${design(id)}/tasks/${e(taskId)}`, body, { "If-Match": `"${version}"` }),
    plans: (taskId: string, signal?: AbortSignal) => getJson<{ items: VerificationPlanVersion[]; total: number }>(
      `${root}/tasks/${e(taskId)}/plan-versions`, signal,
    ),
    appendPlan: (taskId: string, body: VerificationPlanCreateRequest, key?: string) =>
      write<{ plan: VerificationPlanVersion; created: boolean }>(
        "POST", `${root}/tasks/${e(taskId)}/plan-versions`, body, key ? { "Idempotency-Key": key } : {},
      ),
    plan: (taskId: string, planId: string, signal?: AbortSignal) =>
      getJson<VerificationPlanVersion>(`${root}/tasks/${e(taskId)}/plan-versions/${e(planId)}`, signal),
    taskRuns: (taskId: string, signal?: AbortSignal) =>
      getJson<LogicalRunView[]>(`${root}/tasks/${e(taskId)}/runs?limit=100`, signal),
    submit: (id: string, body: RunSubmission, key: string) =>
      write<{ run: LogicalRunView; created: boolean }>("POST", `${design(id)}/runs`, body, { "Idempotency-Key": key }),
    /**
     * Run 的服务端索引：design 收窄、状态过滤、排序与翻页全部落在 SQL，
     * 不再靠 `?limit=100` 截断后在浏览器里筛。游标由服务端签名并绑定
     * scope/actor/filter/sort，条件变了旧游标即失效。
     */
    runs: (query: RunQuery = {}, signal?: AbortSignal) => {
      const params = new URLSearchParams();
      for (const value of query.states ?? []) params.append("states", value);
      if (query.design_id) params.set("design_id", query.design_id);
      if (query.workflow_id) params.set("workflow_id", query.workflow_id);
      if (query.q) params.set("q", query.q);
      params.set("order", query.order ?? "newest");
      params.set("limit", String(query.limit ?? 50));
      if (query.cursor) params.set("cursor", query.cursor);
      return getJson<RunPage>(`${root}/runs?${params.toString()}`, signal);
    },
    designTimeline: (id: string, query: DesignTimelineQuery = {}, signal?: AbortSignal) => {
      const params = new URLSearchParams();
      for (const state of query.states ?? []) params.append("states", state);
      if (query.q?.trim()) params.set("q", query.q.trim());
      params.set("order", query.order ?? "newest");
      params.set("limit", String(query.limit ?? 50));
      if (query.cursor) params.set("cursor", query.cursor);
      return getJson<DesignTimelinePage>(`${design(id)}/timeline?${params.toString()}`, signal);
    },
    /**
     * 已发布报告的服务端索引：过滤、排序与翻页全部落在 SQL，不再靠 `?limit=100` 截断后本地筛。
     * 游标由服务端签名并绑定 scope/actor/filter/sort，条件变了旧游标即失效。
     */
    reports: (query: ReportQuery = {}, signal?: AbortSignal) => {
      const params = new URLSearchParams();
      for (const value of query.states ?? []) params.append("states", value);
      if (query.design_id) params.set("design_id", query.design_id);
      if (query.workflow_id) params.set("workflow_id", query.workflow_id);
      if (query.q) params.set("q", query.q);
      params.set("order", query.order ?? "newest");
      params.set("limit", String(query.limit ?? 50));
      if (query.cursor) params.set("cursor", query.cursor);
      return getJson<ReportPage>(`${root}/reports?${params.toString()}`, signal);
    },
    /**
     * 服务端报告详情：清单头、阶段投影与子资源可用性。数字都来自工具产物，
     * 服务端不解析 Run 状态，也不把状态翻译成结论（红线 1、9）。
     */
    report: (runId: string, version?: number | null, signal?: AbortSignal) =>
      getJson<ReportDetail>(`${report(runId)}${version ? `?version=${version}` : ""}`, signal),
    /** 阶段事实对比：只列 SAME / DIFFERENT / MISSING，不宣称可比性、不给回归结论。 */
    reportComparison: (runId: string, withRunId: string, version?: number | null,
      withVersion?: number | null, signal?: AbortSignal) => {
      const params = new URLSearchParams({ with_run_id: withRunId });
      if (version) params.set("version", String(version));
      if (withVersion) params.set("with_version", String(withVersion));
      return getJson<ReportComparisonView>(`${report(runId)}/comparison?${params.toString()}`, signal);
    },
    reportTestcases: (runId: string, query: ReportEvidenceQuery = {}, signal?: AbortSignal) =>
      getJson<ReportSubResource<TestcasePayload>>(`${report(runId)}/testcases${evidenceParams(query)}`, signal),
    reportFormal: (runId: string, query: ReportEvidenceQuery = {}, signal?: AbortSignal) =>
      getJson<ReportSubResource<FormalPayload>>(`${report(runId)}/formal${evidenceParams(query)}`, signal),
    reportSynthesis: (runId: string, query: ReportEvidenceQuery = {}, signal?: AbortSignal) =>
      getJson<ReportSubResource<SynthesisPayload>>(`${report(runId)}/synthesis${evidenceParams(query)}`, signal),
    reportNetlistSlice: (runId: string, query: { version: number; stage_id: string; path: string[];
      instance?: string; net?: string }, signal?: AbortSignal) => {
      const params = new URLSearchParams({ version: String(query.version), stage_id: query.stage_id });
      for (const part of query.path) params.append("path", part);
      if (query.instance) params.set("instance", query.instance);
      if (query.net) params.set("net", query.net);
      return getJson<ReportSubResource<NetlistSlicePayload>>(`${report(runId)}/synthesis/netlist-slice?${params}`, signal);
    },
    reportCoverage: (runId: string, query: ReportEvidenceQuery = {}, signal?: AbortSignal) =>
      getJson<ReportSubResourcePresence>(`${report(runId)}/coverage${evidenceParams(query)}`, signal),
    reportMutation: (runId: string, query: ReportEvidenceQuery = {}, signal?: AbortSignal) =>
      getJson<ReportSubResourcePresence>(`${report(runId)}/mutation${evidenceParams(query)}`, signal),
    /** 波形索引：大 dump 不整体下载也能拿到信号表与时间范围（IDE-018）。 */
    reportWaveform: (runId: string, query: ReportEvidenceQuery = {}, signal?: AbortSignal) =>
      getJson<ReportSubResource<WaveformIndexPayload>>(`${report(runId)}/waveform${evidenceParams(query)}`, signal),
    /** 按时间窗与路径取样；`signals` 传层级路径，服务端未知路径直接 422。 */
    reportWaveformWindow: (runId: string, query: WaveformWindowQuery, signal?: AbortSignal) => {
      const params = new URLSearchParams({ start_time: String(query.start_time), end_time: String(query.end_time) });
      if (query.version) params.set("version", String(query.version));
      if (query.stage_id) params.set("stage_id", query.stage_id);
      for (const path of query.signals ?? []) params.append("signals", path);
      if (query.max_points) params.set("max_points", String(query.max_points));
      return getJson<ReportSubResource<WaveformWindowPayload>>(`${report(runId)}/waveform/window?${params.toString()}`, signal);
    },
    /**
     * 跨 Run 的持久活动通知：读的是与状态变更同事务落库的事件行，过滤与翻页
     * 全部落在 SQL，不再是 SSE + 事件页拼接出来的内存窗口。游标由服务端签名并
     * 绑定 scope/actor/filter，条件变了旧游标即失效。
     */
    notifications: (query: NotificationQuery = {}, signal?: AbortSignal) => {
      const params = new URLSearchParams();
      for (const value of query.kinds ?? []) params.append("kinds", value);
      if (query.run_id) params.set("run_id", query.run_id);
      params.set("limit", String(query.limit ?? 50));
      if (query.cursor) params.set("cursor", query.cursor);
      return getJson<NotificationPage>(`${root}/notifications?${params.toString()}`, signal);
    },
    run: (id: string, signal?: AbortSignal) => getJson<{ run: LogicalRunView; stages: StageView[]; workflow: WorkflowProfile }>(run(id), signal),
    remoteExecutionLedger: (id: string, signal?: AbortSignal) =>
      getJson<RemoteExecutionLedger>(`${run(id)}/execution-ledger`, signal),
    cancel: (id: string) => write<LogicalRunView>("POST", `${run(id)}/cancel`, {}, {}),
    agentTrace: async (id: string, signal?: AbortSignal) => {
      return parseAgentTrace(await getJson<unknown>(`${run(id)}/agent-trace`, signal), id);
    },
    startDebug: (id: string, stageId: string) =>
      write<DebugExecutionView>("POST", `${run(id)}/debug`, { stage_id: stageId }, {}),
    resumeDebug: (id: string) => write<DebugExecutionView>("POST", `${run(id)}/debug/resume`, {}, {}),
    debugTrace: (id: string, signal?: AbortSignal) => getJson<unknown>(`${run(id)}/debug/trace`, signal),
    decidePatch: (id: string, proposal: string, action: "approve" | "reject", version: number, comment: string) =>
      write<{ decision: PatchDecisionView; proposal: PatchProposalView }>("POST", `${run(id)}/patches/${e(proposal)}/${action}`,
        { expected_version: version, comment }, {}),
    reverify: (id: string, proposalId: string) =>
      write<ReverifyReceiptView>("POST", `${run(id)}/reverify`, { proposal_id: proposalId }, {}),
    patchArtifact: (id: string, proposalId: string, kind: "patch" | "trace" | "diff", path?: string, signal?: AbortSignal) =>
      download(`${run(id)}/patches/${e(proposalId)}/${kind}${path ? `?path=${e(path)}` : ""}`, `${kind}.txt`, signal, 4 * 1024 ** 2),
    job: (id: string, jobId: string, signal?: AbortSignal) => getJson<RunJob>(job(id, jobId), signal),
    retry: (id: string, jobId: string) => write<LogicalRunView>("POST", `${job(id, jobId)}/retry`, {}, {}),
    calls: (id: string, jobId: string, attemptId: string, signal?: AbortSignal) =>
      getJson<ToolCall[]>(`${job(id, jobId)}/attempts/${e(attemptId)}/executions`, signal),
    manifest: (id: string, version: number, signal?: AbortSignal) =>
      download(manifest(id, version), `manifest-${version}.json`, signal, 4 * 1024 ** 2),
    artifact: (id: string, version: number, stage: string, name: string, signal?: AbortSignal, maxBytes = 64 * 1024 ** 2) =>
      download(`${manifest(id, version)}/stages/${e(stage)}/artifacts/${e(name)}`, name, signal, Math.min(maxBytes, 64 * 1024 ** 2)),
    batches: (signal?: AbortSignal) => getJson<RegressionBatch[]>(`${reg}/batches`, signal),
    batch: (id: string, signal?: AbortSignal) => getJson<RegressionBatch>(batch(id), signal),
    capture: (id: string, caseId: string, version: number) => write<unknown>("POST", sample(id, caseId, version), {}, {}),
    result: (id: string, caseId: string, version: number, signal?: AbortSignal) =>
      getJson<unknown>(sample(id, caseId, version), signal),
    baseline: (key: BaselineKey, signal?: AbortSignal) =>
      getJson<unknown>(`${reg}/baselines/${e(key.baseline_id)}/${key.version}`, signal),
    compare: (body: { baseline: BaselineKey; batch_id: string; case_id: string; version: number; axis: ComparisonAxis }) =>
      write<{ comparison_sha256: string; decision: { comparable: boolean; reasons: unknown[]; stages: unknown[] } }>(
        "POST", `${reg}/comparisons`, body, {},
      ),
    /**
     * ORFS 后端提交：202 语义，返回时只有 pending/running，PPA 靠后续轮询取。
     * 响应体是 dict 透传，必须过 parse 才算数（红线 8）。
     */
    submitOrfs: async (body: OrfsRunSubmitBody, signal?: AbortSignal): Promise<OrfsRunView> =>
      parseOrfsRun(await write<unknown>(
        "POST", orfsRoot,
        { tenant: scope.tenant, project: scope.project, workspace: scope.workspace, ...body },
        {}, signal,
      )),
    orfsRuns: async (limit = 20, signal?: AbortSignal, designId?: string): Promise<OrfsRunView[]> =>
      parseOrfsRunList(await getJson<unknown>(`${orfsRoot}?${orfsQuery([
        `limit=${limit}`, ...(designId ? [`design_id=${e(designId)}`] : []),
      ])}`, signal)),
    implementationRunSetup: (signal?: AbortSignal) =>
      getJson<ImplementationRunSetup>(`${root}/implementation/run-setup`, signal),
    orfsRun: async (runId: string, signal?: AbortSignal): Promise<OrfsRunView> =>
      parseOrfsRun(await getJson<unknown>(`${orfsRoot}/${e(runId)}?${orfsQuery()}`, signal)),
    optimizationSessions: (designId: string, signal?: AbortSignal) =>
      getJson<{ items: import('./physicalOptimization').OptimizationSummary[] }>(`${design(designId)}/physical-optimizations`, signal),
    optimizationActivity: (signal?: AbortSignal) =>
      getJson<{ items: import('./physicalOptimization').OptimizationSummary[] }>(`${root}/physical-optimization-activity`, signal),
    optimizationSession: (designId: string, sid: string, signal?: AbortSignal) =>
      getJson<import('./physicalOptimization').OptimizationView>(`${design(designId)}/physical-optimizations/${e(sid)}`, signal),
    optimizationEvidence: (designId: string, sid: string, signal?: AbortSignal) =>
      getJson<Record<string, unknown>>(`${design(designId)}/physical-optimizations/${e(sid)}/evidence`, signal),
    optimizationEventsUrl: (designId: string, sid: string) => `${design(designId)}/physical-optimizations/${e(sid)}/events`,
    createOptimization: (designId: string, body: import('./physicalOptimization').OptimizationRequest, key: string) =>
      write<import('./physicalOptimization').OptimizationView>('POST', `${design(designId)}/physical-optimizations`, body, { 'Idempotency-Key': key }),
    optimizationMessage: (designId: string, sid: string, text: string, version: number) =>
      write<import('./physicalOptimization').OptimizationView>('POST', `${design(designId)}/physical-optimizations/${e(sid)}/messages`, { text, expected_version: version, intent: 'revise' }, {}),
    editOptimization: (designId: string, sid: string, plan: Pick<import('./physicalOptimization').OptimizationPlan, 'proposal' | 'targets' | 'budget' | 'verification_run_id'>, version: number) =>
      write<import('./physicalOptimization').OptimizationView>('PATCH', `${design(designId)}/physical-optimizations/${e(sid)}/plan`, plan, { 'If-Match': String(version) }),
    approveOptimization: (designId: string, sid: string, approval: import('./physicalOptimization').OptimizationApproval) =>
      write<import('./physicalOptimization').OptimizationView>('POST', `${design(designId)}/physical-optimizations/${e(sid)}/approve`, approval, {}),
    resumeOptimization: (designId: string, sid: string) =>
      write<import('./physicalOptimization').OptimizationView>('POST', `${design(designId)}/physical-optimizations/${e(sid)}/resume`, {}, {}),
    cancelOptimization: (designId: string, sid: string) =>
      write<import('./physicalOptimization').OptimizationView>('POST', `${design(designId)}/physical-optimizations/${e(sid)}/cancel`, {}, {}),
    physicalExperiments: (designId: string, signal?: AbortSignal) =>
      getJson<{ items: OrfsExperimentSummary[] }>(`${design(designId)}/physical-experiments`, signal),
    physicalExperiment: (designId: string, experimentId: string, signal?: AbortSignal) =>
      getJson<OrfsExperimentView>(`${design(designId)}/physical-experiments/${e(experimentId)}`, signal),
    submitPhysicalExperiment: (designId: string, body: OrfsExperimentRequest, signal?: AbortSignal) =>
      write<OrfsExperimentView>("POST", `${design(designId)}/physical-experiments`, body, {}, signal),
    orfsArtifact: (runId: string, name: string, signal?: AbortSignal, maxBytes = ORFS_DOWNLOAD_LIMIT) =>
      download(
        `${orfsRoot}/${e(runId)}/artifacts/${e(name)}?${orfsQuery()}`,
        name,
        signal,
        Math.min(maxBytes, name.toLowerCase().endsWith(".def") ? ORFS_DEF_PREVIEW_LIMIT : ORFS_DOWNLOAD_LIMIT),
      ),
    /**
     * 实现流程目录：走同一认证传输层，响应必须过 parse。
     * 这里没有任何前端兜底——后端没登记流程就是空清单，页面据此显示空态。
     */
    implementationFlows: async (signal?: AbortSignal): Promise<ImplementationFlowListView> =>
      parseImplementationFlows(await getJson<unknown>("/api/v3/implementation/flows", signal)),
    implementationEnvironments: async (signal?: AbortSignal): Promise<ImplementationEnvironmentListView> =>
      parseImplementationEnvironments(await getJson<unknown>("/api/v3/implementation/environments", signal)),
  };
}

export type WorkspaceClient = ReturnType<typeof bindWorkspace>;
