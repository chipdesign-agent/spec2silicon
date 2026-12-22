/**
 * IDE v1 设计资产客户端。
 *
 * 与 enterprise.ts 里 legacy 命名空间的边界：同一批 URL 按 Accept 分流，
 * 这里固定 opt-in `application/vnd.chipdesign.ide.v1+json`，不做静默降级；
 * 会话、CSRF、401 与错误体解析全部复用同一个传输层。
 *
 * 分页游标由服务端签名并绑定 scope/主体/过滤/排序，客户端只负责原样回传；
 * 换任何过滤或排序都必须重新从第一页查询。
 */
import { parseFilename } from "./shared";
import type { StructureDocument } from "../lib/blockdiagram/structure";
import type { RtlIndexView } from "../lib/rtlIndex";
import type { SpaceRefV3 } from "./enterprise";

export const IDE_MEDIA_TYPE = "application/vnd.chipdesign.ide.v1+json";

/** 统一传输：与 legacy 请求同源，只是 Accept 固定为 IDE 契约。 */
export type IdeTransport = (path: string, init?: RequestInit, mutating?: boolean) => Promise<Response>;

export type IdeDesignStatus = "active" | "archived";
export type IdeDesignStatusFilter = "active" | "archived" | "all";
export type IdeDesignSort = "created_at:desc" | "created_at:asc" | "head_seq:desc" | "head_seq:asc";

export interface IdeDesignMetadata {
  description: string;
  category: string;
  tags: string[];
  template_source: string | null;
}

export interface IdeDesignView {
  schema: 1;
  design_id: string;
  design_key: string;
  display_name: string;
  top_module: string;
  status: IdeDesignStatus;
  metadata: IdeDesignMetadata;
  metadata_version: number;
  draft_authority: "legacy" | "assets";
  head_revision_id: string | null;
  head_seq: number;
  created_by: string;
  created_at: string;
  updated_at: string;
}

export interface IdePage<T> {
  items: T[];
  next_cursor: string | null;
  has_more: boolean;
  /** 仅精确查询时返回；服务端未给 count 时为 null。 */
  count: number | null;
}

export interface IdeDesignListQuery {
  q?: string;
  status?: IdeDesignStatusFilter;
  category?: string;
  tag?: string;
  sort?: IdeDesignSort;
  limit?: number;
  cursor?: string;
}

export interface IdeDesignCreate {
  schema: 1;
  design_key: string;
  display_name?: string;
  mode: "empty" | "template" | "builder";
  builder?: TemplateSelection & { checksum: string };
  /** mode=empty 必填；mode=template 必须省略（模板顶层由服务端固定）。 */
  top_module?: string;
  /** mode=template 必填；取值只能来自模板目录。 */
  template?: string;
  description?: string;
  category?: string;
  tags?: string[];
}

export interface IdeDesignPatch {
  schema: 1;
  display_name?: string;
  status?: IdeDesignStatus;
  description?: string;
  category?: string;
  tags?: string[];
}

export interface IdeTemplatePort {
  name: string;
  direction: "input" | "output" | "inout";
  width: number;
}

export interface IdeTemplateParameter {
  name: string;
  value: number | string;
}

export interface IdeTemplateClock {
  domain: string;
  clock: string;
  reset: string;
  reset_active: number;
  reset_timing: "synchronous" | "asynchronous";
}

export interface IdeTemplateView {
  schema: 1;
  template: string;
  display_name: string;
  summary: string;
  difficulty: "beginner" | "basic" | "intermediate" | "advanced" | null;
  level: "L0" | "L1" | "L2" | "L3" | "L4";
  top_module: string;
  ports: IdeTemplatePort[];
  parameters: IdeTemplateParameter[];
  clocks: IdeTemplateClock[];
  /** 设计内逻辑路径（与模板创建同一映射），不暴露仓库布局。 */
  source_files: string[];
  spec_checksum: string;
  verification_package: string;
}

export interface BuilderOption {
  template: string; title: string; summary: string; registered: boolean;
  defaults: Record<string, number>; choices: Record<string, number[]>;
}
export interface TemplateConfig {
  template: string; parameters: Record<string, number>; clock_period_ns: number | null; enhanced: boolean;
}
export interface TemplateSuggestion {
  cases: string[]; testbench: string; assertions: string; original: string; replacement: string;
}
export interface TemplateSelection { config: TemplateConfig; suggestion?: TemplateSuggestion | null }
export interface TemplatePreview {
  top: string; rtl: string; diff: string; path: string; ports: IdeTemplatePort[]; clocks: string[];
  package: "legacy" | "enhanced-v1" | "experimental"; version: number;
  base_checksum: string; spec_checksum: string; requirements: string[]; cases: string[]; formal: string[];
  visible_tests: number; hidden_tests: number; checksum: string;
  lint_receipt?: string | null;
}
export interface TemplateAdvice {
  reason: string; source: string; config: TemplateConfig | null; suggestion?: TemplateSuggestion | null;
}
export interface IdeTemplateList {
  builder?: BuilderOption[];
  schema: 1;
  items: IdeTemplateView[];
}

export interface IdeDeclaredPort {
  name: string;
  direction: "input" | "output" | "inout";
  width: number;
}

export interface IdeConstraintDigest {
  name: string;
  kind: "sva" | "sdc" | "spec" | "other";
  digest: string;
}

export interface IdeSourceFile {
  path: string;
  role: "source" | "header";
  size_bytes: number;
  file_digest: string;
  /** 服务端完整性引用；界面不展示，也不参与任何前端判定。 */
  artifact: unknown;
}

export interface IdeSourceDraft {
  schema: 4;
  design_id: string;
  base_revision_id: string | null;
  top_module: string;
  entry_file: string | null;
  files: IdeSourceFile[];
  compile_order: string[];
  include_dirs: string[];
  parameters: Record<string, number>;
  declared_ports: IdeDeclaredPort[] | null;
  constraints: IdeConstraintDigest[];
  design_configuration: { verification_package: string; synthesis?: unknown; formal?: unknown };
  /** 生成映射与验证资产本轮不展示：前端不解释其结构，也不据此做任何判定。 */
  generation: unknown[];
  assets: unknown[];
  legacy_toolchain: Record<string, unknown> | null;
}

export interface IdeSourceDraftView {
  schema: 1;
  design_id: string;
  source_version: number;
  checksum: string;
  updated_by: string;
  updated_at: string;
  draft: IdeSourceDraft;
  divergent_files: string[];
}

export interface IdeLegacyCanvasPreview {
  design_id: string;
  legacy: IdeDraftPrecondition;
  draft: StructureDocument;
}

export interface IdeLegacyCanvasUpgrade {
  design_id: string;
  draft_authority: "assets";
  replayed: boolean;
}

export interface IdeStructureDraftView {
  schema: 1;
  design_id: string;
  structure_version: number;
  checksum: string;
  semantic_checksum: string;
  updated_by: string;
  updated_at: string;
  /** 结构画布文档；读回后由 lib/blockdiagram/structure 严格解析，不在这里放宽。 */
  draft: StructureDocument;
}

export interface IdeRevisionView {
  schema: 1;
  design_id: string;
  revision_id: string;
  seq: number;
  identity_schema: 1 | 2;
  snapshot_hash: string;
  parent_revision_id: string | null;
  message: string;
  created_by: string;
  created_at: string;
  source: IdeSourceDraft;
  structure: unknown;
}

export interface IdeRevisionSummary {
  schema: 1;
  design_id: string;
  revision_id: string;
  seq: number;
  snapshot_hash: string;
  parent_revision_id: string | null;
  restored_from: string | null;
  message: string;
  created_by: string;
  created_at: string;
  top_module: string;
  entry_file: string;
  verification_package: string;
  file_count: number;
  total_bytes: number;
  /** 账本行原样投影；identity_schema 只能由详情端点判定。 */
  manifest_identity_required: boolean;
}

export interface IdeRevisionListQuery {
  limit?: number;
  cursor?: string;
}

export interface IdeFieldDelta {
  path: string;
  before_exists: boolean;
  after_exists: boolean;
  before: unknown;
  after: unknown;
}

export interface IdeSourceChange {
  path: string;
  change: "added" | "removed" | "modified";
  before: Record<string, unknown> | null;
  after: Record<string, unknown> | null;
  text_changed: boolean;
  hunks: string[];
  omitted_reason: "binary" | "comparison_budget" | "output_budget" | null;
}

export interface IdeObjectDelta {
  id: string;
  change: "added" | "removed" | "modified";
  fields: IdeFieldDelta[];
}

export interface IdeStructureDelta {
  before_presence: "present" | "legacy_absent";
  after_presence: "present" | "legacy_absent";
  semantic_changed: boolean;
  document_changed: boolean;
  blocks: IdeObjectDelta[];
  nets: IdeObjectDelta[];
  document_fields: IdeFieldDelta[];
}

export interface IdeRevisionDiff {
  schema: "design-revision-diff@2";
  design_id: string;
  before: { revision_id: string; identity_schema: 1 | 2; snapshot_hash: string };
  after: { revision_id: string; identity_schema: 1 | 2; snapshot_hash: string };
  identical: boolean;
  files: IdeSourceChange[];
  structure: IdeStructureDelta;
  configuration: IdeFieldDelta[];
  assets: IdeFieldDelta[];
  generation: IdeFieldDelta[];
  checksum: string;
}

export interface IdeDraftPair {
  source: IdeSourceDraftView;
  structure: IdeStructureDraftView;
  source_etag: string;
  structure_etag: string;
}

export interface IdeRestoreRequest {
  schema: 1;
  source: IdeDraftPrecondition;
  structure: IdeDraftPrecondition;
  confirmation: boolean;
  accept_legacy_absent: boolean;
}

export interface IdeRestorePreview {
  schema: 1;
  design_id: string;
  revision_id: string;
  current: IdeDraftPair;
  target_source: IdeSourceDraft;
  target_structure: unknown;
  requires_legacy_absent_confirmation: boolean;
}

export interface IdeRestoreView {
  schema: 1;
  design_id: string;
  restored_from: string;
  drafts: IdeDraftPair;
}

export interface IdeDraftPrecondition {
  version: number;
  checksum: string;
}

/** 单文件读回：草稿态带 source_version/source_checksum，Revision 只读浏览时二者为 null。 */
export interface IdeSourceFileView {
  schema: 1;
  design_id: string;
  path: string;
  role: "source" | "header";
  text: string;
  checksum: string;
  size_bytes: number;
  source_version: number | null;
  source_checksum: string | null;
  revision_id: string | null;
}

export interface RegionBinding {
  path: string;
  checksum: string;
  first_line: number;
  last_line: number;
}

export interface RegionQuestion {
  scope_id: string | null;
  block_ids: string[];
  net_ids: string[];
  structure_version: number;
  structure_checksum: string;
  base_revision_id: string | null;
  question: string;
  intent: "analyze" | "change";
  share_source: boolean;
  binding: RegionBinding | null;
}

export interface RegionAdvice {
  scope_checksum: string;
  revision_id: string | null;
  facts: { id: string; detail: string }[];
  targets: (RegionBinding & { origin: "external" | "manual"; module: string })[];
  summary: string | null;
  items: { title: string; detail: string; evidence: string[] }[];
  model_state: "available" | "unavailable" | "invalid_output";
  provenance: string | null;
  mode: string | null;
  change_blocked: string | null;
  proposal: {
    proposal_id: string;
    base_revision_id: string;
    preview_checksum: string;
    target: RegionAdvice["targets"][number];
    before: string;
    after: string;
    diff: string;
    expires_at: string;
    verified: false;
  } | null;
}

export interface IdeSourceFileWrite {
  schema: 1;
  text: string;
  role: "source" | "header";
}

export interface IdeCommitRequest {
  schema: 1;
  source: IdeDraftPrecondition;
  structure: IdeDraftPrecondition;
  message: string;
}

export interface IdeCommitView {
  schema: 1;
  created: boolean;
  revision: IdeRevisionView;
}

export interface IdeImportFile {
  path: string;
  role: "source" | "header";
  size_bytes: number;
  checksum: string;
}

export interface IdeImportPreview {
  schema: 1;
  design_id: string;
  import_id: string;
  zip_checksum: string;
  zip_size: number;
  files: IdeImportFile[];
  entry_suggestion: string | null;
  total_bytes: number;
  conflicts: string[];
  warnings: string[];
}

export interface IdeImportApplyRequest {
  schema: 1;
  source: IdeDraftPrecondition;
  entry_file: string | null;
  overwrite: boolean;
}

export interface IdeImportApply {
  schema: 1;
  design_id: string;
  import_id: string;
  applied: string[];
  source_version: number;
  source_checksum: string;
}

/**
 * 结构校验：服务端只读当前双草稿，不接受客户端载荷，
 * 所以「先保存再校验」是唯一正确顺序。
 */
export interface IdeStructureValidate {
  schema: 1;
  design_id: string;
  source: IdeDraftPrecondition;
  structure: IdeDraftPrecondition;
  structure_semantic_checksum: string;
  ok: boolean;
  diagnostics: string[];
}

export interface IdeGenerationFile {
  path: string;
  role: "source";
  size_bytes: number;
  checksum: string;
  text: string;
}

export interface IdeGenerationPreview {
  schema: 1;
  design_id: string;
  generation_id: string;
  generator_version: string;
  /** 预览固定在这对草稿版本上；应用前必须重新读回确认它们没变。 */
  source: IdeDraftPrecondition;
  structure: IdeDraftPrecondition;
  structure_semantic_checksum: string;
  files: IdeGenerationFile[];
  entry_suggestion: string | null;
  checks: string[];
  warnings: string[];
  /** conflicts 按当前草稿动态计算，不入库，因此同一 generation 重读可能变化。 */
  conflicts: string[];
  provenance: string;
  model: string | null;
  spec_source: "registry" | "requirement";
  attempts: number;
}

export interface IdeGenerationApplyRequest {
  schema: 1;
  generation_id: string;
  source: IdeDraftPrecondition;
  structure: IdeDraftPrecondition;
  entry_file: string | null;
  overwrite: boolean;
}

export interface IdeGenerationApply {
  schema: 1;
  design_id: string;
  generation_id: string;
  applied: string[];
  replaced: string[];
  divergent: string[];
  source_version: number;
  source_checksum: string;
}

/** 读回的正文连同强 ETag：写入前置条件只能来自这里，不能由前端拼装。 */
export interface IdeResource<T> {
  body: T;
  etag: string | null;
}

function listPath(base: string, query: IdeDesignListQuery): string {
  const params = new URLSearchParams();
  if (query.q) params.set("q", query.q);
  if (query.status) params.set("status", query.status);
  if (query.category) params.set("category", query.category);
  if (query.tag) params.set("tag", query.tag);
  if (query.sort) params.set("sort", query.sort);
  if (query.limit !== undefined) params.set("limit", String(query.limit));
  if (query.cursor) params.set("cursor", query.cursor);
  const text = params.toString();
  return text ? `${base}?${text}` : base;
}

/** 同一会话的 IDE 契约业务模块；所有入口都固定在显式 workspace 内。 */
export function bindIdeDesigns(transport: IdeTransport, scope: SpaceRefV3) {
  const e = encodeURIComponent;
  const root = `/api/v3/workspaces/${[scope.tenant, scope.project, scope.workspace].map(e).join("/")}`;
  const designs = `${root}/designs`;
  const design = (id: string) => `${designs}/${e(id)}`;

  async function read<T>(path: string, signal?: AbortSignal): Promise<IdeResource<T>> {
    const response = await transport(path, { signal });
    return { body: (await response.json()) as T, etag: response.headers.get("ETag") };
  }

  async function readBody<T>(path: string, signal?: AbortSignal): Promise<T> {
    return (await read<T>(path, signal)).body;
  }

  async function write<T>(
    method: string,
    path: string,
    body: unknown,
    extra: Record<string, string> = {},
    signal?: AbortSignal,
  ): Promise<IdeResource<T>> {
    const response = await transport(path, {
      method,
      headers: { "Content-Type": "application/json", ...extra },
      body: JSON.stringify(body),
      signal,
    }, true);
    return { body: (await response.json()) as T, etag: response.headers.get("ETag") };
  }

  /** 无请求体的写操作（预检/删除类）：仍然走 CSRF 与错误体解析，不能降级成 GET。 */
  async function send<T>(method: string, path: string, extra: Record<string, string> = {}): Promise<IdeResource<T>> {
    const response = await transport(path, { method, headers: extra }, true);
    return { body: (await response.json()) as T, etag: response.headers.get("ETag") };
  }

  /** 预检类 POST 与删除共用同一实现，保证 CSRF 与错误体解析一致。 */
  function post<T>(path: string): Promise<IdeResource<T>> {
    return send<T>("POST", path);
  }

  /** 逻辑路径按段编码：斜杠保持为分隔符，其余字符全部转义，不泄露也不接受宿主路径。 */
  function filePath(id: string, path: string, revisionId?: string): string {
    const encoded = path.split("/").map(e).join("/");
    return `${design(id)}/files/${encoded}${revisionId ? `?revision_id=${e(revisionId)}` : ""}`;
  }

  function revisionPath(id: string, query: IdeRevisionListQuery): string {
    const params = new URLSearchParams();
    if (query.limit !== undefined) params.set("limit", String(query.limit));
    if (query.cursor) params.set("cursor", query.cursor);
    const text = params.toString();
    return text ? `${design(id)}/revisions?${text}` : `${design(id)}/revisions`;
  }

  return {
    /**
     * 把已配好 Accept / CSRF / 401 / 错误体的 IDE 传输层随命名空间一起交出，
     * 其他 IDE 模块（验证侧 ideVerification.ts）复用同一份会话实现，
     * 而不是再写一套认证逻辑。仅用于同源 /api/v3 路径。
     */
    request: transport,
    listDesigns: (query: IdeDesignListQuery = {}, signal?: AbortSignal) =>
      readBody<IdePage<IdeDesignView>>(listPath(designs, query), signal),
    templates: (signal?: AbortSignal) => readBody<IdeTemplateList>(`${root}/design-templates`, signal),
    templatePreview: (body: TemplateSelection, signal?: AbortSignal) =>
      write<TemplatePreview>("POST", `${root}/design-templates/preview`, body, {}, signal).then(r => r.body),
    templateAdvice: (body: { task: "select" | "match" | "verification" | "variant"; requirement: string; language: string; config?: TemplateConfig }, signal?: AbortSignal) =>
      write<TemplateAdvice>("POST", `${root}/design-templates/template-advice`, body, {}, signal).then(r => r.body),
    createDesign: (body: IdeDesignCreate, key: string) =>
      write<IdeDesignView>("POST", designs, body, { "Idempotency-Key": key }),
    design: (id: string, signal?: AbortSignal) => read<IdeDesignView>(design(id), signal),
    patchDesign: (id: string, body: IdeDesignPatch, ifMatch: string) =>
      write<IdeDesignView>("PATCH", design(id), body, { "If-Match": ifMatch }),
    sourceDraft: (id: string, signal?: AbortSignal) =>
      read<IdeSourceDraftView>(`${design(id)}/draft`, signal),
    legacyCanvasPreview: (id: string, signal?: AbortSignal) =>
      readBody<IdeLegacyCanvasPreview>(`${design(id)}/structure/legacy-upgrade`, signal),
    upgradeLegacyCanvas: async (id: string, legacy: IdeDraftPrecondition) =>
      (await write<IdeLegacyCanvasUpgrade>("POST", `${design(id)}/structure/legacy-upgrade`, { legacy, confirmed: true })).body,
    structureDraft: (id: string, signal?: AbortSignal) =>
      read<IdeStructureDraftView>(`${design(id)}/structure/draft`, signal),
    revision: (id: string, revisionId: string, signal?: AbortSignal) =>
      readBody<IdeRevisionView>(`${design(id)}/revisions/${e(revisionId)}`, signal),
    rtlIndex: (id: string, revisionId: string, signal?: AbortSignal) =>
      readBody<RtlIndexView>(`${design(id)}/revisions/${e(revisionId)}/rtl-index`, signal),
    buildRtlIndex: (id: string, revisionId: string, signal?: AbortSignal) =>
      write<RtlIndexView>("POST", `${design(id)}/revisions/${e(revisionId)}/rtl-index`, {}, {}, signal).then(r => r.body),
    /** 历史列表：服务端按 seq 降序稳定 keyset，游标签名并绑定 scope/主体/设计。 */
    revisions: (id: string, query: IdeRevisionListQuery = {}, signal?: AbortSignal) =>
      readBody<IdePage<IdeRevisionSummary>>(revisionPath(id, query), signal),
    revisionDiff: (id: string, baseRevisionId: string, compareRevisionId: string, signal?: AbortSignal) =>
      readBody<IdeRevisionDiff>(`${design(id)}/revisions/${e(baseRevisionId)}/diff/${e(compareRevisionId)}`, signal),
    /**
     * 恢复预检：返回的 ETag 就是 restore 的 If-Match，
     * body 必须用同一份 current 双草稿版本，二者一起构成前置条件。
     */
    restorePreview: (id: string, revisionId: string) =>
      post<IdeRestorePreview>(`${design(id)}/revisions/${e(revisionId)}/restore-preview`),
    restore: (id: string, revisionId: string, body: IdeRestoreRequest, ifMatch: string, key: string) =>
      write<IdeRestoreView>("POST", `${design(id)}/revisions/${e(revisionId)}/restore`, body, {
        "If-Match": ifMatch,
        "Idempotency-Key": key,
      }),
    regionAdvice: (id: string, body: RegionQuestion, signal?: AbortSignal) =>
      write<RegionAdvice>("POST", `${design(id)}/region-advice`, body, {}, signal),
    confirmRegion: (id: string, proposalId: string, checksum: string, key: string) =>
      write<IdeCommitView>("POST", `${design(id)}/region-proposals/${e(proposalId)}/confirm`,
        { preview_checksum: checksum, confirmed: true }, { "Idempotency-Key": key }),
    commit: (id: string, body: IdeCommitRequest, key: string) =>
      write<IdeCommitView>("POST", `${design(id)}/revisions`, body, { "Idempotency-Key": key }),
    /**
     * 单文件读取：草稿态返回文件级 ETag（保存/重命名/删除的 If-Match），
     * 带 revision_id 时只读，写入会被服务端拒绝。
     */
    file: (id: string, path: string, revisionId?: string, signal?: AbortSignal) =>
      read<IdeSourceFileView>(filePath(id, path, revisionId), signal),
    /** 已有文件用文件级 ETag；新建文件用整草稿 ETag（文件尚不存在，拿不到文件级 ETag）。 */
    putFile: (id: string, path: string, body: IdeSourceFileWrite, ifMatch: string) =>
      write<IdeSourceDraftView>("PUT", filePath(id, path), body, { "If-Match": ifMatch }),
    renameFile: (id: string, path: string, target: string, ifMatch: string) =>
      write<IdeSourceDraftView>("PATCH", filePath(id, path), { schema: 1, target }, { "If-Match": ifMatch }),
    deleteFile: (id: string, path: string, ifMatch: string) =>
      send<IdeSourceDraftView>("DELETE", filePath(id, path), { "If-Match": ifMatch }),
    /** 整草稿回写（入口文件与编译顺序）：body 必须是刚读到的草稿原文，只改允许的字段。 */
    saveSourceDraft: (id: string, draft: IdeSourceDraft, ifMatch: string) =>
      write<IdeSourceDraftView>("PUT", `${design(id)}/draft`, draft, { "If-Match": ifMatch }),
    /**
     * 结构草稿回写：body 是原始 rtl-structure@1 文档（不是视图包装），
     * If-Match 只能来自刚读到的 GET structure/draft 响应。
     */
    saveStructureDraft: (id: string, document: StructureDocument, ifMatch: string) =>
      write<IdeStructureDraftView>("PUT", `${design(id)}/structure/draft`, document, { "If-Match": ifMatch }),
    /** 结构→RTL 可推导性校验：无请求体，读的是服务端当前双草稿。 */
    validateStructure: (id: string) => post<IdeStructureValidate>(`${design(id)}/structure/validate`),
    /** 生成预览：幂等键必须跟随同一段需求文本，重放返回 200 而不是再次调用生成器。 */
    generate: (id: string, requirement: string, key: string) =>
      write<IdeGenerationPreview>("POST", `${design(id)}/generate`, { schema: 1, requirement }, {
        "Idempotency-Key": key,
      }),
    /** 按 id 重读预览：conflicts/warnings 会按当前草稿重算。 */
    generation: (id: string, generationId: string, signal?: AbortSignal) =>
      read<IdeGenerationPreview>(`${design(id)}/generations/${e(generationId)}`, signal),
    /**
     * 应用生成结果：If-Match 绑定请求体声明的源码草稿前置条件，
     * 因此必须传「刚读到的源码草稿 ETag」与同一份 version/checksum。
     */
    applyGeneration: (id: string, body: IdeGenerationApplyRequest, ifMatch: string, key: string) =>
      write<IdeGenerationApply>("POST", `${design(id)}/generation-applications`, body, {
        "If-Match": ifMatch,
        "Idempotency-Key": key,
      }),
    /** ZIP 预检：服务端只解析归档并登记会话，不写入草稿。 */
    importPreview: async (id: string, archive: Blob): Promise<IdeResource<IdeImportPreview>> => {
      const response = await transport(`${design(id)}/imports`, {
        method: "POST",
        headers: { "Content-Type": "application/zip" },
        body: archive,
      }, true);
      return { body: (await response.json()) as IdeImportPreview, etag: response.headers.get("ETag") };
    },
    /**
     * 应用导入：If-Match 绑定请求体声明的源码草稿前置条件，
     * 因此必须传「刚读到的草稿 ETag」与同一份 version/checksum。
     */
    importApply: (id: string, importId: string, body: IdeImportApplyRequest, ifMatch: string, key: string) =>
      write<IdeImportApply>("POST", `${design(id)}/imports/${e(importId)}/apply`, body, {
        "If-Match": ifMatch,
        "Idempotency-Key": key,
      }),
    exportRevision: async (id: string, revisionId: string, signal?: AbortSignal) => {
      const response = await transport(`${design(id)}/exports?revision_id=${e(revisionId)}`, { signal });
      return {
        blob: await response.blob(),
        filename: parseFilename(response.headers.get("content-disposition"), `design-${id}-${revisionId}.zip`),
      };
    },
  };
}

export type IdeDesignClient = ReturnType<typeof bindIdeDesigns>;

