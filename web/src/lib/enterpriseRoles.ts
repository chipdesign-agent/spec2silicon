/**
 * v3 角色判定：只用于提前禁用明显越权的入口。
 *
 * 真正的授权在服务端（``app/security/authorization.py`` 的 ``MIN_ROLE``），
 * 这里的规则必须与之一致；本地判定放行不代表动作会成功，服务端 403 一律原样展示。
 *
 * 角色的作用域继承规则：
 * - 团队层绑定覆盖该团队下所有项目与工作区；
 * - 项目层绑定只覆盖该项目及其工作区，不会升级为团队层权限；
 * - 工作区层绑定只覆盖该工作区。
 */
import type { RoleViewV3, RoleV3 } from "../api/enterprise";

export const ROLE_RANK: Record<RoleV3, number> = {
  viewer: 0,
  auditor: 0,
  developer: 1,
  project_admin: 2,
  tenant_admin: 3,
};

export function roleAtLeast(role: RoleV3 | null | undefined, required: RoleV3): boolean {
  if (role === null || role === undefined) {
    return false;
  }
  if (required === "auditor") return role === "auditor";
  return ROLE_RANK[role] >= ROLE_RANK[required];
}

function highest(roles: readonly RoleV3[]): RoleV3 | null {
  let best: RoleV3 | null = null;
  for (const role of roles) {
    if (best === null || ROLE_RANK[role] > ROLE_RANK[best]) {
      best = role;
    }
  }
  return best;
}

/** 团队级动作（建项目、读审计）只认团队层绑定。 */
export function tenantRole(roles: readonly RoleViewV3[], tenant: string): RoleV3 | null {
  const matches: RoleV3[] = [];
  for (const item of roles) {
    if (item.level === "tenant" && item.tenant === tenant) {
      matches.push(item.role);
    }
  }
  return highest(matches);
}

/** 项目级动作（建工作区）由团队层与该项目层绑定共同覆盖。 */
export function projectRole(
  roles: readonly RoleViewV3[],
  tenant: string,
  project: string,
): RoleV3 | null {
  const matches: RoleV3[] = [];
  for (const item of roles) {
    if (item.tenant !== tenant) {
      continue;
    }
    if (item.level === "tenant" || (item.level === "project" && item.project === project)) {
      matches.push(item.role);
    }
  }
  return highest(matches);
}

/** 可读审计的团队：只有团队层 tenant_admin 才满足服务端门槛。 */
export function auditTenants(roles: readonly RoleViewV3[]): string[] {
  const seen: string[] = [];
  for (const item of roles) {
    if (item.level !== "tenant" || item.role !== "tenant_admin") {
      continue;
    }
    if (!seen.includes(item.tenant)) {
      seen.push(item.tenant);
    }
  }
  return seen;
}

/** 可见团队：任意一层绑定都意味着该团队至少部分可见。 */
export function visibleTenants(roles: readonly RoleViewV3[]): string[] {
  const seen: string[] = [];
  for (const item of roles) {
    if (!seen.includes(item.tenant)) {
      seen.push(item.tenant);
    }
  }
  return seen;
}
