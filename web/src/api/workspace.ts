import type { DownloadedArtifactV3, ExecutionViewV3, JobViewV3, ResourceRequestV3, SpaceRefV3 } from "./enterprise";
import type { CanvasAdvice, CanvasAdviceModule, CanvasAdviceNet, CanvasAdvicePort, CanvasAdviceRequest } from "./canvasAdvice";
import type { OrfsRunSubmitBody, OrfsRunView } from "./orfs";
import { parseOrfsRun, parseOrfsRunList } from "./orfs";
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

export interface RepairArtifactRef {
  run_id: string; name: string; filename: string; checksum: string; version: number; size_bytes: number;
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
}

/** 同一会话传输层，所有统一入口都固定在显式 workspace 内。 */
export function bindWorkspace(transport: Transport, scope: SpaceRefV3) {
  const e = encodeURIComponent;
  const root = `/api/v3/workspaces/${[scope.tenant, scope.project, scope.workspace].map(e).join("/")}`;
  const design = (id: string) => `${root}/designs/${e(id)}`;
  const revision = (id: string, rev: string) => `${design(id)}/revisions/${e(rev)}`;
  const run = (id: string) => `${root}/runs/${e(id)}`;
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
    canvasAdvice: (body: CanvasAdviceRequest, signal?: AbortSignal) =>
      write<CanvasAdvice>("POST", `${root}/canvas/advice`, body, {}, signal),
    overview: (signal?: AbortSignal) => getJson<Overview>(`${root}/overview`, signal),
    designs: (signal?: AbortSignal) => getJson<{ items: DesignSummary[] }>(`${root}/designs?limit=100`, signal),
    createDesign: (body: { design_key: string; display_name: string; top_module: string }) =>
      write<DesignDetail>("POST", `${root}/designs`, body, {}),
    design: (id: string, signal?: AbortSignal) => getJson<DesignDetail>(design(id), signal),
    generate: (id: string, body: DiagramGenerationRequest) =>
      write<DiagramGeneration>("POST", `${design(id)}/generate`, body, {}),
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
    tasks: (id: string, includeArchived = false, signal?: AbortSignal) => getJson<{ items: VerificationTaskView[]; total: number }>(
      `${design(id)}/tasks?limit=100${includeArchived ? "&include_archived=true" : ""}`, signal,
    ),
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
    runs: (signal?: AbortSignal) => getJson<LogicalRunView[]>(`${root}/runs?limit=100`, signal),
    run: (id: string, signal?: AbortSignal) => getJson<{ run: LogicalRunView; stages: StageView[]; workflow: WorkflowProfile }>(run(id), signal),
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
    orfsRuns: async (limit = 20, signal?: AbortSignal): Promise<OrfsRunView[]> =>
      parseOrfsRunList(await getJson<unknown>(`${orfsRoot}?${orfsQuery([`limit=${limit}`])}`, signal)),
    orfsRun: async (runId: string, signal?: AbortSignal): Promise<OrfsRunView> =>
      parseOrfsRun(await getJson<unknown>(`${orfsRoot}/${e(runId)}?${orfsQuery()}`, signal)),
  };
}

export type WorkspaceClient = ReturnType<typeof bindWorkspace>;
