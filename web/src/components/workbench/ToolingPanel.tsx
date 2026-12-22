/**
 * 工作台抽屉里的「工具注册」段。
 *
 * 回答三个用户会问的问题，且只用服务端真实数据：
 * 1. 这个项目登记了哪些 EDA 工具、能不能进阶段路由（条目级 enabled + adapter 批准 + 健康）；
 * 2. 工具组归属谁——Registry 条目只落在团队级或项目级作用域（后端
 *    `RegistryEntry._check_scope` 直接拒绝工作区级条目），所以**同一项目下的所有工作区
 *    共用这一套登记**，不是每个工作区一套；
 * 3. 想加工具该去哪儿：走 `/settings/providers`（Registry 管理 + 执行 Provider），
 *    并按实例鉴权模式与角色说明能不能写——这台实例 `CDA_AUTH_MODE=none` 时后端
 *    fail-closed 拒绝 Registry 写入，这里就直说「只读」，不摆必然失败的按钮。
 *
 * 没有登记就是没有登记：绝不把容器里 `which verilator` 之类的环境事实伪装成注册条目。
 */
import { Link } from "react-router-dom";

import { useT } from "../../i18n/I18nContext";
import { useProductSession } from "../ProductSessionContext";
import { useAbortableLoad } from "../../hooks/useAbortableLoad";
import { useEnterpriseAuthMode } from "../../hooks/useEnterpriseAuthMode";
import { projectRole, roleAtLeast } from "../../lib/enterpriseRoles";
import { registryWriteBlocked, routingNote, summarizeTooling } from "../../lib/tooling";
import { describeError } from "./describeError";

export function ToolingPanel() {
  const { client, session, scope } = useProductSession();
  const t = useT();
  const authMode = useEnterpriseAuthMode();

  const entries = useAbortableLoad(
    (signal) => (scope
      ? client.registryEntries({ tenant: scope.tenant, project: scope.project, include_disabled: true, limit: 100 }, signal)
      : Promise.resolve(null)),
    [client, scope],
  );

  const items = entries.data?.items ?? [];
  const summary = summarizeTooling(items);
  const admin = scope !== null
    && roleAtLeast(projectRole(session.data?.roles ?? [], scope.tenant, scope.project), "project_admin");
  const blocked = registryWriteBlocked(authMode, admin);
  const counts = entries.loading
    ? t("workbench.tooling.loading")
    : `${summary.total} ${t("workbench.tooling.entries")} · ${summary.enabled} ${t("workbench.tooling.enabled")} · ${summary.healthy} ${t("workbench.tooling.healthy")} · ${summary.routable} ${t("workbench.tooling.routable")}`;

  return (
    <details className="workbench-tooling">
      <summary className="workbench-tooling-summary">
        <span className="workbench-tooling-title">{t("workbench.tooling.title")}</span>
        <span className="muted">{counts}</span>
      </summary>

      {scope ? (
        <p className="muted workbench-tooling-scope">{t("workbench.tooling.projectScope")}</p>
      ) : null}

      {entries.error ? (
        <p className="inline-error" role="alert">{describeError(entries.error)}</p>
      ) : null}

      {!entries.loading && !entries.error && items.length === 0 ? (
        <p className="workbench-note" role="status">{t("workbench.tooling.empty")}</p>
      ) : null}

      {items.length > 0 ? (
        <ul className="workbench-tooling-list">
          {items.map((entry) => {
            const note = routingNote(entry);
            const stages = entry.revision.capabilities.map((capability) => capability.stage).join(", ");
            return (
              <li key={`${entry.tenant}/${entry.project ?? ""}/${entry.entry_id}`}>
                <span className="workbench-tooling-name">{entry.display_name}</span>
                <span className="muted mono">{entry.entry_id}</span>
                {" · "}{entry.kind} · {entry.transport} · {entry.source_kind}
                {" · "}{entry.status} · {entry.health.effective_state}
                {entry.health.expired ? ` (${t("workbench.tooling.expired")})` : ""}
                {stages ? <span className="muted"> · {stages}</span> : null}
                {note ? <span className="inline-error"> · {t(`workbench.tooling.note.${note}`)}</span> : null}
              </li>
            );
          })}
        </ul>
      ) : null}

      {summary.stages.length > 0 ? (
        <p className="muted workbench-tooling-stages">
          {t("workbench.tooling.stages")}: {summary.stages.join(", ")}
        </p>
      ) : null}

      <p className="workbench-note">
        {t("workbench.tooling.how")}{" "}
        <Link to="/settings/providers" onClick={(event) => event.stopPropagation()}>
          {t("workbench.tooling.open")}
        </Link>
      </p>
      {blocked ? (
        <p className="workbench-note" role="status">{t(`workbench.tooling.blocked.${blocked}`)}</p>
      ) : (
        <p className="workbench-note" role="status">{t("workbench.tooling.canWrite")}</p>
      )}
      <p className="muted workbench-tooling-caveat">{t("workbench.tooling.noFakePass")}</p>
    </details>
  );
}
