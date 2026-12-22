/**
 * 项目创建的纯规则层。
 *
 * 为什么单独抽出来：线上真实报错是 `INVALID_REQUEST: 请求校验失败`，
 * 用户只看得到这六个字，看不到到底是哪个字段、违反了什么规则——因为服务端
 * 把字段级原因放在 `context.errors[].msg`，而旧的错误展示只读 code/message。
 * 这里把两件事收口：
 * 1. 提交前按**后端同一套**规则（`app/security/scope.py` 的 SCOPE_ID_PATTERN，
 *    以及 `ProjectCreateRequest` 的 `_scope_id`）先拦一道；
 * 2. 提交后把 422 的字段级原因摊平出来，不让用户对着「校验失败」猜。
 *
 * 规则不放宽：前端只是提前说明，真正的门禁仍在服务端；两者不一致时以服务端为准，
 * 所以这里照抄而不是另写一套「看起来更宽松」的规则。
 */
import { ApiError } from "../api/shared";

/** 与后端 `SCOPE_ID_PATTERN` 逐字符一致：1..24 位，小写字母/数字开头。 */
export const SCOPE_ID_PATTERN = /^[a-z0-9][a-z0-9_-]{0,23}$/;

/** 后端 display_name 上限 200；这里按输入框口径收紧到 128。 */
export const DISPLAY_NAME_MAX = 128;

export type ScopeIdField = "tenant" | "project" | "workspace";

const MAX_LENGTH = 24;

/**
 * 返回空串表示合法；否则返回可直接当作 i18n key 后缀的问题码，
 * 便于界面用英文说明规则，同时保留服务端原文可对照。
 */
export function scopeIdIssue(field: ScopeIdField, raw: string): string {
  const value = raw.trim();
  if (value.length === 0) return `${field}.empty`;
  if (value.length > MAX_LENGTH) return `${field}.tooLong`;
  if (!SCOPE_ID_PATTERN.test(value)) return `${field}.pattern`;
  return "";
}

export function isValidScopeId(raw: string): boolean {
  return SCOPE_ID_PATTERN.test(raw.trim());
}

export interface FieldIssue {
  /** 表单字段名（尽力从 `loc` 里推），推不出来时为空。 */
  field: string;
  message: string;
}

/**
 * 摊平 422 的字段级原因。只认服务端确实返回的 `context.errors`，
 * 不在这里编造文案：非 422、或没有 errors 时返回空数组，由调用方回落通用错误。
 */
export function validationIssues(cause: unknown): FieldIssue[] {
  if (!(cause instanceof ApiError) || cause.status !== 422) return [];
  const errors = cause.context?.errors;
  if (!Array.isArray(errors)) return [];
  const issues: FieldIssue[] = [];
  for (const item of errors) {
    if (!item || !Array.isArray(item.loc)) continue;
    // FastAPI 的 loc 形如 ["body", "project"]：字段名取末段。
    const field = String(item.loc[item.loc.length - 1] ?? "");
    const message = typeof item.msg === "string" ? item.msg.replace(/^Value error,\s*/, "").trim() : "";
    if (message) issues.push({ field, message });
  }
  return issues;
}

/**
 * 一个项目对应一个工作区：工作区标识直接沿用项目标识。
 *
 * 后端仍保留 tenant → project → workspace 三层（存储命名空间与 run_id 都依赖第三层），
 * 但产品口径不再让用户处理「项目下有 N 个工作区」：建项目时同名建一个工作区，
 * 界面直接进入该项目的工作区。历史遗留的多工作区项目不隐藏，另行说明。
 */
export function projectWorkspaceId(project: string): string {
  return project.trim();
}

/** 卡片主入口应当直接进入的那个项目工作区（不存在时返回 null，由界面给出创建按钮）。 */
export function primaryWorkspace<T extends { project: string | null; workspace: string | null }>(
  spaces: T[],
  project: string,
): T | null {
  const inProject = spaces.filter((space) => space.project === project && space.workspace !== null);
  // 1:1 规范优先：同名的那个；找不到才退回该项目下第一个可访问工作区（遗留数据）。
  return inProject.find((space) => space.workspace === project) ?? inProject[0] ?? null;
}
