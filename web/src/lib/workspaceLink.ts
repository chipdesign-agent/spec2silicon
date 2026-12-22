/**
 * v3 工作区路径构造与「最近访问」记忆。
 *
 * 侧栏把 v3 工作区作为主入口，但侧栏本身在 `/workspaces/*` 之外也要渲染，
 * 所以当前空间优先从路由解析，解析不到才回落到这里记录的最近一次访问。
 * 所有存储访问都包在 try/catch 里：隐私模式或存储被禁用时只是「没有记忆」，
 * 侧栏退化成「选一个工作区」，不能因此抛错。
 */

export const RECENT_SPACE_KEY = "cda.workspace.recent.v1";
export const RECENT_DESIGN_KEY = "cda.workspace.recentDesign.v1";

export interface WorkspaceScope {
  tenant: string;
  project: string;
  workspace: string;
}

export interface RecentDesign {
  scope: WorkspaceScope;
  designId: string;
}

function isNonEmptyString(value: unknown): value is string {
  return typeof value === "string" && value.length > 0;
}

function isScope(value: unknown): value is WorkspaceScope {
  if (!value || typeof value !== "object") return false;
  const candidate = value as Record<string, unknown>;
  return (
    isNonEmptyString(candidate.tenant) &&
    isNonEmptyString(candidate.project) &&
    isNonEmptyString(candidate.workspace)
  );
}

function safeRead(key: string): unknown {
  try {
    const raw = window.localStorage.getItem(key);
    return raw === null ? null : JSON.parse(raw);
  } catch {
    return null;
  }
}

function safeWrite(key: string, value: unknown): void {
  try {
    window.localStorage.setItem(key, JSON.stringify(value));
  } catch {
    // 存储不可用时只是丢记忆，不影响导航本身。
  }
}

export function sameScope(a: WorkspaceScope, b: WorkspaceScope): boolean {
  return a.tenant === b.tenant && a.project === b.project && a.workspace === b.workspace;
}

export function workspaceHref(scope: WorkspaceScope): string {
  const segments = [scope.tenant, scope.project, scope.workspace];
  return `/workspaces/${segments.map(encodeURIComponent).join("/")}`;
}

export function designCanvasHref(scope: WorkspaceScope, designId: string): string {
  return `${workspaceHref(scope)}/designs/${encodeURIComponent(designId)}/canvas`;
}

/**
 * 从 pathname 解析当前空间；不在 `/workspaces/<t>/<p>/<w>` 下时返回 null。
 * 手动粘贴的非法百分号编码按「解析不到」处理，不抛 URIError。
 */
export function scopeFromPath(pathname: string): WorkspaceScope | null {
  const match = /^\/workspaces\/([^/]+)\/([^/]+)\/([^/]+)(?:\/|$)/.exec(pathname);
  if (!match) return null;
  const [, tenant, project, workspace] = match;
  // noUncheckedIndexedAccess 下分组捕获仍是 string | undefined，先收窄再解码。
  if (tenant === undefined || project === undefined || workspace === undefined) return null;
  try {
    const scope = {
      tenant: decodeURIComponent(tenant),
      project: decodeURIComponent(project),
      workspace: decodeURIComponent(workspace),
    };
    return isScope(scope) ? scope : null;
  } catch {
    return null;
  }
}

export function rememberWorkspace(scope: WorkspaceScope): void {
  if (!isScope(scope)) return;
  safeWrite(RECENT_SPACE_KEY, { tenant: scope.tenant, project: scope.project, workspace: scope.workspace });
}

export function readRecentWorkspace(): WorkspaceScope | null {
  const value = safeRead(RECENT_SPACE_KEY);
  return isScope(value) ? { tenant: value.tenant, project: value.project, workspace: value.workspace } : null;
}

export function rememberDesign(scope: WorkspaceScope, designId: string): void {
  if (!isScope(scope) || !isNonEmptyString(designId)) return;
  safeWrite(RECENT_DESIGN_KEY, { scope: { ...scope }, designId });
}

/** 只有记录的设计属于当前空间时才返回，避免跨空间跳到无权访问的画布。 */
export function readRecentDesign(scope: WorkspaceScope | null): RecentDesign | null {
  if (!scope) return null;
  const value = safeRead(RECENT_DESIGN_KEY);
  if (!value || typeof value !== "object") return null;
  const candidate = value as Record<string, unknown>;
  if (!isScope(candidate.scope) || !isNonEmptyString(candidate.designId)) return null;
  const stored = candidate.scope as WorkspaceScope;
  if (!sameScope(stored, scope)) return null;
  return {
    scope: { tenant: stored.tenant, project: stored.project, workspace: stored.workspace },
    designId: candidate.designId,
  };
}

/**
 * 记忆里的设计已经不存在时必须清掉，否则侧栏与设计页会反复把用户带到 404。
 *
 * 只在**确实读到过这个 id** 时删除，避免并发页面把用户刚打开的新设计抹掉；
 * 存储不可用时只是清不掉记忆，不能因此抛错。
 */
export function forgetDesign(scope: WorkspaceScope | null, designId: string): void {
  if (!scope || !isNonEmptyString(designId)) return;
  const recent = readRecentDesign(scope);
  if (!recent || recent.designId !== designId) return;
  try {
    window.localStorage.removeItem(RECENT_DESIGN_KEY);
  } catch {
    // 存储被禁用时本来就没有记忆可清。
  }
}
