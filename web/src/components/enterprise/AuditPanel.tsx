/**
 * 租户审计面板（v3）：只读最近的授权与治理记录。
 *
 * 读取需要团队层 tenant_admin；没有该角色时不发请求，也不展示空表，
 * 而是明确写出缺少的角色，避免把"无权读取"误读成"没有审计记录"。
 */
import { useMemo, useState } from "react";

import type { EnterpriseClient, RoleViewV3 } from "../../api/enterprise";
import { useAbortableLoad } from "../../hooks/useAbortableLoad";
import { errorMessage } from "../../lib/errors";
import { auditTenants } from "../../lib/enterpriseRoles";
import { formatTimestamp } from "../../lib/format";
import { Panel } from "../Panel";
import { useT } from "../../i18n/I18nContext";

const AUDIT_LIMIT = 100;

interface AuditPanelProps {
  client: EnterpriseClient;
  roles: readonly RoleViewV3[];
}

export function AuditPanel({ client, roles }: AuditPanelProps) {
  const t = useT();
  const tenants = useMemo(() => auditTenants(roles), [roles]);
  const [selected, setSelected] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const active =
    selected !== null && tenants.includes(selected) ? selected : tenants[0] ?? null;

  const audit = useAbortableLoad(
    async (signal) => (active === null ? null : client.audit(active, AUDIT_LIMIT, signal)),
    [client, active],
  );
  const items = (audit.data?.items ?? []).filter((item) =>
    [item.subject, item.action, item.outcome, item.target_type, item.target_id, item.reason, item.request_id]
      .some((value) => (value ?? "").toLowerCase().includes(query.trim().toLowerCase())));

  if (tenants.length === 0) {
    return (
      <Panel title={t("access.audit")}>
        <p className="muted">
          Reading audit events requires tenant_admin on a tenant. None of your grants currently
          qualify, so no request is sent.
        </p>
      </Panel>
    );
  }

  return (
    <Panel
      title={t("access.audit")}
      actions={
        <div className="access-panel-actions">
        <label className="access-search"><span className="sr-only">{t("access.searchAudit")}</span>
          <input type="search" placeholder={t("access.searchAudit")} value={query}
            onChange={(event) => setQuery(event.target.value)} /></label>
        <button
          type="button"
          className="button"
          onClick={audit.refresh}
          disabled={audit.loading}
        >
          {audit.loading ? "Loading…" : t("common.refresh")}
        </button>
        </div>
      }
    >
      {tenants.length > 1 ? (
        <div className="row">
          <label>
            <span>Tenant </span>
            <select
              value={active ?? ""}
              onChange={(event) => setSelected(event.target.value)}
            >
              {tenants.map((item) => (
                <option key={item} value={item}>
                  {item}
                </option>
              ))}
            </select>
          </label>
        </div>
      ) : (
        <p className="muted mono">{active}</p>
      )}

      {audit.error ? <p className="inline-error">{errorMessage(audit.error)}</p> : null}
      {!audit.error && audit.data === null ? (
        <p className="muted">{audit.loading ? "Loading audit events…" : "No audit data."}</p>
      ) : null}
      {audit.data !== null && audit.data.items.length === 0 ? (
        <p className="muted">No audit events recorded for this tenant yet.</p>
      ) : null}
      {audit.data !== null && audit.data.items.length > 0 && items.length === 0 ?
        <p className="muted">No matching events in the latest {AUDIT_LIMIT} events.</p> : null}
      {items.length > 0 ? (
        <div className="table-scroll">
          <table className="table table-compact">
            <thead>
              <tr>
                <th>Time</th>
                <th>Subject</th>
                <th>Action</th>
                <th>Outcome</th>
                <th>Target</th>
                <th>Reason</th>
                <th>Request</th>
              </tr>
            </thead>
            <tbody>
              {items.map((item) => (
                <tr key={`${item.created_at}:${item.subject}:${item.action}:${item.request_id}`}>
                  <td>{formatTimestamp(item.created_at)}</td>
                  <td className="mono">{item.subject}</td>
                  <td>{item.action}</td>
                  <td>
                    <span
                      className={`badge ${item.outcome === "allowed" ? "badge-ok" : "badge-bad"}`}
                    >
                      {item.outcome}
                    </span>
                  </td>
                  <td className="mono muted">
                    {item.target_type === "" ? "—" : `${item.target_type}:${item.target_id}`}
                  </td>
                  <td className="muted">{item.reason || "—"}</td>
                  <td className="mono muted">{item.request_id || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </Panel>
  );
}
