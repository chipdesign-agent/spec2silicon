/**
 * 工具注册信息的展示口径（纯函数，便于单测）。
 *
 * 为什么需要：工作台过去只列「可提交的流程」，完全不告诉用户这个项目到底登记了
 * 哪些 EDA 工具、健康状态如何、能不能进路由——而 Registry 是**项目级**的共享工具组，
 * 同一项目下的所有工作区用的是同一套登记（见 `app/registry/models.py`：
 * 条目只能落在团队级或项目级作用域，`visible_in` 沿层级向下覆盖）。
 * 所以这里的计数与「一对一工作区」无关，必须按项目口径说清楚。
 */
import type { RegistryEntryViewV3 } from "../api/enterprise";

export interface ToolingSummary {
  total: number;
  enabled: number;
  healthy: number;
  /** 真正能被阶段路由选中的条目：启用 + adapter/parser 已获批准。 */
  routable: number;
  /** 覆盖到的阶段（去重、保持后端枚举顺序）。 */
  stages: string[];
}

const STAGE_ORDER = ["lint", "sim", "formal", "cov", "synth"] as const;

export function summarizeTooling(items: readonly RegistryEntryViewV3[]): ToolingSummary {
  const enabled = items.filter((item) => item.status === "enabled");
  const stages = new Set<string>();
  for (const item of enabled) {
    for (const capability of item.revision.capabilities) stages.add(capability.stage);
  }
  return {
    total: items.length,
    enabled: enabled.length,
    healthy: enabled.filter((item) => item.health.effective_state === "healthy").length,
    routable: enabled.filter((item) => item.revision.adapter_approved).length,
    stages: STAGE_ORDER.filter((stage) => stages.has(stage)),
  };
}

/** 该登记能不能进入验证路由；不能时必须说原因，不能只显示「enabled」。 */
export function routingNote(entry: RegistryEntryViewV3): string {
  if (entry.status === "tombstoned") return "tombstoned";
  if (entry.status === "disabled") return "disabled";
  if (!entry.revision.adapter_approved) return "adapterUnapproved";
  if (entry.revision.capabilities.length === 0) return "noCapabilities";
  if (entry.health.effective_state === "unknown" && !entry.health.expired) return "neverProbed";
  return "";
}

/**
 * 登记入口是否可用。
 *
 * 口径与 `RemoteProvidersPage` 完全一致：写 Registry 需要实例处于已认证模式
 * （`oidc` / `local_token`）**且**在该团队拥有 project_admin 及以上。
 * `CDA_AUTH_MODE=none` 的单机实例上后端 fail-closed 拒绝写入，
 * 界面必须直说「这台实例禁用了认证，所以只能读」，不能摆一个点了必失败的按钮。
 */
export function registryWriteBlocked(authMode: string, atLeastProjectAdmin: boolean): string {
  if (authMode === "none") return "authDisabled";
  if (!["oidc", "local", "local_token"].includes(authMode)) return "authUnknown";
  if (!atLeastProjectAdmin) return "insufficientRole";
  return "";
}
