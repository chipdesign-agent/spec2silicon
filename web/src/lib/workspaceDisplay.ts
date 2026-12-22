/**
 * 空间展示规则（纯函数，便于单测）。
 *
 * 界面上该出现的是「人取的名字」，不是内部标识。此前顶栏与侧栏直接把
 * `tenant/project/workspace` 三元组印给用户，于是 `default / dev` 看起来像某种
 * 环境开关——其实 `dev` 只是 `CDA_AUTH_MODE=local_token` 自动创建的隐式工作区
 * ID（`none` 模式那一个叫 `local`），生产 OIDC 部署同样会显示管理员自己取的 ID，
 * 它既不是开发模式标记，也不会因为换成生产就消失。
 *
 * 规则收在这里：显示名缺失才回落 ID，原始路径与 owner/visibility 只给管理员看。
 */
import type { RoleV3, SpaceViewV3 } from "../api/enterprise";
import { workspaceHref, type WorkspaceScope } from "./workspaceLink";

export interface SpaceLabel {
  /** 主文案：工作区显示名；没有显示名时回落工作区 ID。 */
  primary: string;
  /** 次文案：所属项目显示名；缺失时回落项目 ID，再缺失回落团队 ID。 */
  secondary: string;
  /** 主文案是否来自 ID 回落：界面据此标成等宽小字，不伪装成正式名称。 */
  idFallback: boolean;
}

/** 只有这两级角色才应该看到内部标识与治理入口；viewer/developer 只看名字。 */
const ADMIN_ROLES: readonly RoleV3[] = ["project_admin", "tenant_admin"];

function trimmed(value: string | null | undefined): string {
  return (value ?? "").trim();
}

export function spaceLabel(space: SpaceViewV3): SpaceLabel {
  const name = trimmed(space.workspace_name);
  const workspaceId = space.workspace ?? "";
  // 团队级/项目级绑定没有工作区：主文案继续往上退到项目名、团队名，
  // 不能退成空字符串——浏览器验收就出现过一条名字完全空白的列表项。
  const ownerLabel = trimmed(space.project_name) || space.project
    || trimmed(space.tenant_name) || space.tenant;
  return {
    primary: name || workspaceId || ownerLabel,
    secondary: trimmed(space.project_name) || space.project || space.tenant,
    idFallback: name.length === 0,
  };
}

/** 团队级/项目级绑定没有工作区，不能拼出可点的空间路径。 */
export function scopeOf(space: SpaceViewV3): WorkspaceScope | null {
  if (!space.project || !space.workspace) return null;
  return { tenant: space.tenant, project: space.project, workspace: space.workspace };
}

export function spaceHref(space: SpaceViewV3): string | null {
  const scope = scopeOf(space);
  return scope ? workspaceHref(scope) : null;
}

export function isSpaceAdmin(role: RoleV3): boolean {
  return ADMIN_ROLES.includes(role);
}

/** 内部三元组；只作为管理员诊断信息与 title 回落，不作可见标签。 */
export function scopePath(space: SpaceViewV3): string {
  return [space.tenant, space.project, space.workspace].filter(Boolean).join("/");
}

export function findSpace(spaces: SpaceViewV3[], scope: WorkspaceScope | null): SpaceViewV3 | null {
  if (!scope) return null;
  return spaces.find((space) => space.tenant === scope.tenant
    && space.project === scope.project && space.workspace === scope.workspace) ?? null;
}

export interface ProjectGroup {
  tenant: string;
  project: string;
  title: string;
  spaces: SpaceViewV3[];
}

/** 按项目分组，顺序保持服务端返回顺序（服务端已按可见性与时间排好）。 */
export function groupByProject(spaces: SpaceViewV3[]): ProjectGroup[] {
  const groups = new Map<string, ProjectGroup>();
  for (const space of spaces) {
    if (!space.project) continue;
    const key = `${space.tenant}/${space.project}`;
    const existing = groups.get(key);
    if (existing) {
      existing.spaces.push(space);
      continue;
    }
    groups.set(key, {
      tenant: space.tenant,
      project: space.project,
      title: trimmed(space.project_name) || space.project,
      spaces: [space],
    });
  }
  return [...groups.values()];
}
