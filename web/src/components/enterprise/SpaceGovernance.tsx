/**
 * 单个工作区的治理面板（v3）：服务令牌、旧 run 映射。
 *
 * 每个写动作都由服务端重新授权；这里只按会话里的有效角色禁用明确越权的入口，
 * 并把 403 的原因原样展示，不假装成功。成员与映射列表按当前空间重新拉取，
 * 切换空间时旧结果不会当成新空间的结论。
 */
import { useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";

import type {
  EnterpriseClient,
  RoleV3,
  RoleViewV3,
  ServiceTokenCreatedV3,
  SpaceRefV3,
  SpaceViewV3,
} from "../../api/enterprise";
import { useAbortableLoad } from "../../hooks/useAbortableLoad";
import { useEnterpriseAction, type NotifyFn } from "../../hooks/useEnterpriseAction";
import { errorMessage } from "../../lib/errors";
import { projectRole, roleAtLeast } from "../../lib/enterpriseRoles";
import { spaceKey } from "../../lib/canvasScope";
import { formatTimestamp } from "../../lib/format";
import { CopyButton } from "../CopyButton";
import { Panel } from "../Panel";
import { useT } from "../../i18n/I18nContext";

/** 服务令牌同样只允许 viewer/developer（服务端硬性限制）。 */
const TOKEN_ROLES: readonly RoleV3[] = ["viewer", "developer"];

interface SpaceGovernanceProps {
  client: EnterpriseClient;
  roles: readonly RoleViewV3[];
  subject: string;
  space: SpaceRefV3;
  view: SpaceViewV3 | null;
  onChanged: () => void;
  notify: NotifyFn;
  section?: "all" | "tokens" | "legacy" | "hidden";
  onTokenPendingChange?: (pending: boolean) => void;
}

export function SpaceGovernance({
  client,
  roles,
  subject,
  space,
  view,
  onChanged,
  notify,
  section = "all",
  onTokenPendingChange,
}: SpaceGovernanceProps) {
  const t = useT();
  const scope = spaceKey(space);
  const legacy = useAbortableLoad((signal) => client.legacyRuns(space, signal), [client, scope]);

  const role = view?.role ?? null;
  const isOwner = view !== null && view.owner !== null && view.owner === subject;
  // ``role`` 是**工作区访问级别**：服务端在 workspace 层最多绑到 developer
  // （ALLOWED_ROLES[WORKSPACE]），把它拿去比 project_admin 永远不会成立。
  // 项目/团队角色是另一套绑定，必须各用各的依据，否则要么摆出无法达到的条件，
  // 要么把所有者确实有权的入口藏起来。
  const projectAdmin = roleAtLeast(projectRole(roles, space.tenant, space.project), "project_admin");
  // 服务令牌：工作区所有者或项目管理员（服务端 _require_workspace_admin 同口径）；
  // 同时要满足 CREATE_RUN 的 developer 门槛，避免摆出必然 403 的按钮。
  const canManageTokens = (isOwner && roleAtLeast(role, "developer")) || projectAdmin;
  // MANAGE_ASSETS 门槛是 project_admin，但资源挂在个人工作区里，写门禁还要
  // 工作区级直接绑定（authorize() 两道都过），因此两个条件都要看。
  const canManageAssets = projectAdmin && roleAtLeast(role, "developer");
  const tokenAction = useEnterpriseAction(notify);
  const revokeTokenAction = useEnterpriseAction(notify);
  const mapAction = useEnterpriseAction(notify);

  const [tokenSubject, setTokenSubject] = useState("service:");
  const [tokenRole, setTokenRole] = useState<RoleV3>("developer");
  const [tokenTtlDays, setTokenTtlDays] = useState("90");
  const [issued, setIssued] = useState<ServiceTokenCreatedV3 | null>(null);
  useEffect(() => { onTokenPendingChange?.(issued !== null || tokenAction.pending); },
    [issued, tokenAction.pending, onTokenPendingChange]);
  const [tokenId, setTokenId] = useState("");
  const [legacyRunId, setLegacyRunId] = useState("");
  const [legacyNote, setLegacyNote] = useState("");

  // 与服务端 ServiceTokenRequest 对齐：300s ≤ ttl ≤ 365d。
  const ttlSeconds = Math.round(Number(tokenTtlDays) * 86400);
  const ttlValid =
    Number.isFinite(ttlSeconds) && ttlSeconds >= 300 && ttlSeconds <= 365 * 86400;
  const tokenSubjectValid = tokenSubject.trim().length > "service:".length;

  const onIssueToken = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    // 失败不清空已经展示过的令牌：它的值只返回一次，清掉就再也拿不回来。
    await tokenAction.run(async () => {
      const created = await client.issueServiceToken({
        subject: tokenSubject.trim(),
        tenant: space.tenant,
        project: space.project,
        workspace: space.workspace,
        role: tokenRole,
        ttl_s: ttlSeconds,
      });
      setIssued(created);
      return `Service token issued: ${created.subject} (expires ${created.expires_at})`;
    });
  };

  const onRevokeToken = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const ok = await revokeTokenAction.run(async () => {
      const result = await client.revokeServiceToken(tokenId.trim());
      return `Service token ${result.detail}`;
    });
    if (ok) {
      setTokenId("");
    }
  };

  const onMapLegacy = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const ok = await mapAction.run(async () => {
      const result = await client.mapLegacyRun({
        tenant: space.tenant,
        project: space.project,
        workspace: space.workspace,
        legacy_run_id: legacyRunId.trim(),
        note: legacyNote.trim(),
      });
      return `Legacy run ${result.detail}: ${legacyRunId.trim()}`;
    });
    if (ok) {
      setLegacyRunId("");
      setLegacyNote("");
      legacy.refresh();
      onChanged();
    }
  };

  return (
    <>
      <div hidden={section !== "all" && section !== "tokens"}>
      <Panel
        title={t("access.tokens")}
      >
        <h3 className="access-form-title">{t("access.issue")}</h3>
        <form className="token-form" onSubmit={(event) => void onIssueToken(event)}>
          <label>
            Subject
            <input
              value={tokenSubject}
              onChange={(event) => setTokenSubject(event.target.value)}
              placeholder="service:ci-runner"
              spellCheck={false}
              disabled={!canManageTokens}
            />
          </label>
          <label>
            Role
            <select
              value={tokenRole}
              onChange={(event) => setTokenRole(event.target.value as RoleV3)}
              disabled={!canManageTokens}
            >
              {TOKEN_ROLES.map((item) => (
                <option key={item} value={item}>
                  {item}
                </option>
              ))}
            </select>
          </label>
          <label>
            TTL (days)
            <input
              value={tokenTtlDays}
              onChange={(event) => setTokenTtlDays(event.target.value)}
              inputMode="numeric"
              disabled={!canManageTokens}
            />
          </label>
          <button
            type="submit"
            className="button"
            disabled={
              !canManageTokens
              || !ttlValid
              || !tokenSubjectValid
              || issued !== null
              || tokenAction.pending
            }
            title={
              issued !== null
                ? "Copy and hide the current token before issuing another"
                : ttlValid
                  ? "Issue a service token"
                  : "TTL must be between 300 seconds and 365 days"
            }
          >
            {tokenAction.pending ? "Issuing…" : t("access.issue")}
          </button>
        </form>
        {tokenAction.error ? <p className="inline-error">{tokenAction.error}</p> : null}

        {issued !== null ? (
          <div className="stack">
            <p className="inline-error">
              Copy this value now. It is shown once and cannot be recovered; only its hash is stored.
            </p>
            <code className="token-value">{issued.token}</code>
            <div className="row">
              <CopyButton value={issued.token} label="Copy token" />
              <span className="muted mono">{issued.token_id}</span>
              <span className="muted">expires {formatTimestamp(issued.expires_at)}</span>
              <button type="button" className="link-button" onClick={() => setIssued(null)}>
                Hide
              </button>
            </div>
          </div>
        ) : null}

        <h3 className="access-form-title">{t("access.revokeToken")}</h3>
        <form className="token-form" onSubmit={(event) => void onRevokeToken(event)}>
          <label>
            Token id
            <input
              value={tokenId}
              onChange={(event) => setTokenId(event.target.value)}
              placeholder="tok_…"
              spellCheck={false}
              disabled={!canManageTokens}
            />
          </label>
          <button
            type="submit"
            className="button"
            disabled={!canManageTokens || tokenId.trim() === "" || revokeTokenAction.pending}
          >
            {revokeTokenAction.pending ? "Revoking…" : t("access.revokeToken")}
          </button>
        </form>
        <details className="access-help"><summary>Token permissions</summary><p className="muted">
          Token ids are not listable through the API. Keep the id returned at issue time to revoke
          the token. Issuing and revoking require the workspace owner or a project admin.
        </p></details>
        {revokeTokenAction.error ? <p className="inline-error">{revokeTokenAction.error}</p> : null}
      </Panel>
      </div>

      <div hidden={section !== "all" && section !== "legacy"}>
      <Panel
        title={t("access.mappings")}
        actions={
          <button
            type="button"
            className="button"
            onClick={legacy.refresh}
            disabled={legacy.loading}
          >
            {legacy.loading ? "Loading…" : "Refresh"}
          </button>
        }
      >
        {legacy.error ? <p className="inline-error">{errorMessage(legacy.error)}</p> : null}
        {!legacy.error && legacy.data === null ? (
          <p className="muted">{legacy.loading ? "Loading mappings…" : "No mapping data."}</p>
        ) : null}
        {legacy.data !== null && legacy.data.items.length === 0 ? (
          <p className="muted">No legacy run is mapped to this workspace yet.</p>
        ) : null}
        {legacy.data !== null && legacy.data.items.length > 0 ? (
          <div className="table-scroll">
            <table className="table table-compact">
              <thead>
                <tr>
                  <th>Run</th>
                  <th>Mapped by</th>
                  <th>Mapped at</th>
                  <th>Note</th>
                </tr>
              </thead>
              <tbody>
                {legacy.data.items.map((item) => (
                  <tr key={item.legacy_run_id}>
                    <td className="mono">
                      <Link to={`/runs/${item.legacy_run_id}`}>{item.legacy_run_id}</Link>
                    </td>
                    <td className="mono">{item.mapped_by}</td>
                    <td>{formatTimestamp(item.mapped_at)}</td>
                    <td className="muted">{item.note || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : null}

        <form className="token-form" onSubmit={(event) => void onMapLegacy(event)}>
          <label>
            Legacy run id
            <input
              value={legacyRunId}
              onChange={(event) => setLegacyRunId(event.target.value)}
              placeholder="v2-2026…"
              spellCheck={false}
              disabled={!canManageAssets}
            />
          </label>
          <label>
            Note
            <input
              value={legacyNote}
              onChange={(event) => setLegacyNote(event.target.value)}
              placeholder="why this run belongs here"
              maxLength={200}
              disabled={!canManageAssets}
            />
          </label>
          <button
            type="submit"
            className="button"
            disabled={!canManageAssets || legacyRunId.trim() === "" || mapAction.pending}
          >
            {mapAction.pending ? "Mapping…" : t("access.mapRun")}
          </button>
        </form>
        {!canManageAssets ? (
          <p className="muted">
            Mapping legacy runs needs project_admin in this project plus a direct workspace
            binding of developer or above.
          </p>
        ) : null}
        {mapAction.error ? <p className="inline-error">{mapAction.error}</p> : null}
      </Panel>
      </div>
    </>
  );
}
