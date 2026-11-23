/**
 * Canvas 企业作用域解析：URL 里的 ?space= 只作为“在已授权空间中选择”的提示。
 *
 * 真正的授权空间来自 v3 会话；未知、越权或格式错误的 scope 一律忽略，
 * 绝不由前端拼出一个未授权的 tenant/project/workspace 去请求 Canvas。
 */
import type {
  LegacyMappingListV3,
  SpaceRefV3,
  SpaceViewV3,
} from "../api/enterprise";

const SEGMENT_RE = /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/;

export function spaceKey(space: SpaceRefV3): string {
  return `${space.tenant}/${space.project}/${space.workspace}`;
}

/** 只接受 ``tenant/project/workspace`` 三段安全 ID；租户级或多余段落一律拒绝。 */
export function parseSpaceParam(raw: string | null): SpaceRefV3 | null {
  if (raw === null) {
    return null;
  }
  const parts = raw.trim().split("/");
  if (parts.length !== 3) {
    return null;
  }
  const [tenant, project, workspace] = parts;
  if (
    tenant === undefined
    || project === undefined
    || workspace === undefined
    || !SEGMENT_RE.test(tenant)
    || !SEGMENT_RE.test(project)
    || !SEGMENT_RE.test(workspace)
  ) {
    return null;
  }
  return { tenant, project, workspace };
}

/** 会话里的租户级/项目级授权没有 workspace，不能用于 Canvas；按 key 去重。 */
export function workspaceSpaces(spaces: readonly SpaceViewV3[]): SpaceRefV3[] {
  const seen = new Set<string>();
  const result: SpaceRefV3[] = [];
  for (const space of spaces) {
    if (space.project === null || space.workspace === null) {
      continue;
    }
    const ref: SpaceRefV3 = {
      tenant: space.tenant,
      project: space.project,
      workspace: space.workspace,
    };
    const key = spaceKey(ref);
    if (seen.has(key)) {
      continue;
    }
    seen.add(key);
    result.push(ref);
  }
  return result;
}

/** 优先使用 URL 指定的空间，但必须命中已授权集合；否则退回第一个。 */
export function chooseSpace(
  spaces: readonly SpaceRefV3[],
  raw: string | null,
): SpaceRefV3 | null {
  const requested = parseSpaceParam(raw);
  if (requested !== null) {
    const key = spaceKey(requested);
    const match = spaces.find((space) => spaceKey(space) === key);
    if (match !== undefined) {
      return match;
    }
  }
  return spaces[0] ?? null;
}

/**
 * v2 run 是否登记在当前空间。
 *
 * 列表本来由服务端按空间过滤，这里再逐条比对 legacy_run_id；
 * 没有映射就是没有映射，不根据 run 名前缀猜测归属。
 */
export function isRunMapped(
  mappings: LegacyMappingListV3 | null,
  runId: string,
): boolean {
  if (mappings === null) {
    return false;
  }
  return mappings.items.some((item) => item.legacy_run_id === runId);
}
