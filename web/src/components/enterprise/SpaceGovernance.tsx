/**
 * 单个工作区的治理面板（v3）：可见性、成员、服务令牌、旧 run 映射。
 *
 * 每个写动作都由服务端重新授权；这里只按会话里的有效角色禁用明确越权的入口，
 * 并把 403 的原因原样展示，不假装成功。成员与映射列表按当前空间重新拉取，
 * 切换空间时旧结果不会当成新空间的结论。
 */
import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";

import type {
  EnterpriseClient,
  RoleV3,
  RoleViewV3,
  ServiceTokenCreatedV3,
  SpaceRefV3,
  SpaceViewV3,
  VisibilityV3,
} from "../../api/enterprise";
import { useAbortableLoad } from "../../hooks/useAbortableLoad";
import { useEnterpriseAction, type NotifyFn } from "../../hooks/useEnterpriseAction";
import { errorMessage } from "../../lib/errors";
import { projectRole, roleAtLeast, tenantRole } from "../../lib/enterpriseRoles";
import { spaceKey } from "../../lib/canvasScope";
import { formatTimestamp } from "../../lib/format";
import { CopyButton } from "../CopyButton";
import { Panel } from "../Panel";

/** 服务令牌同样只允许 viewer/developer（服务端硬性限制）。 */
const TOKEN_ROLES: readonly RoleV3[] = ["viewer", "developer"];

type GrantScope = "workspace" | "project" | "tenant";

/**
 * 各层级可授予的角色（对齐 ALLOWED_ROLES）：tenant_admin 只能落在团队层，
 * project_admin 不能落在个人工作区。
 */
const GRANT_ROLES: Record<GrantScope, readonly RoleV3[]> = {
  workspace: ["viewer", "developer"],
  project: ["viewer", "developer", "project_admin"],
  tenant: ["viewer", "developer", "project_admin", "tenant_admin"],
};

/** 授予作用域：工作区 → 项目 → 团队。 */
const GRANT_SCOPES: readonly { id: GrantScope; label: string }[] = [
  { id: "workspace", label: "This workspace" },
  { id: "project", label: "Project" },
  { id: "tenant", label: "Tenant" },
];

interface SpaceGovernanceProps {
  client: EnterpriseClient;
  roles: readonly RoleViewV3[];
  subject: string;
  space: SpaceRefV3;
  view: SpaceViewV3 | null;
  onChanged: () => void;
  notify: NotifyFn;
}

export function SpaceGovernance({
  client,
  roles,
  subject,
  space,
  view,
  onChanged,
  notify,
}: SpaceGovernanceProps) {
  const scope = spaceKey(space);
  const members = useAbortableLoad((signal) => client.members(space, signal), [client, scope]);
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
  // 工作区成员只由所有者管理：服务端 require_can_grant 对 workspace 层要求
  // “可见 + 是所有者（或自助退出）”，项目管理员也不能替他人增删成员。
  const canManageMembers = isOwner && roleAtLeast(role, "developer");
  // MANAGE_ASSETS 门槛是 project_admin，但资源挂在个人工作区里，写门禁还要
  // 工作区级直接绑定（authorize() 两道都过），因此两个条件都要看。
  const canManageAssets = projectAdmin && roleAtLeast(role, "developer");
  const canGrantRow = (target: string) => canManageMembers || target === subject;
  // 可见性只能由所有者改：管理员不能替他人公开私有源码。
  const canPublish = isOwner && roleAtLeast(role, "developer");
  const visibility: VisibilityV3 = view?.visibility ?? "private";

  const [memberSubject, setMemberSubject] = useState("");
  const [memberRole, setMemberRole] = useState<RoleV3>("developer");
  const [grantScope, setGrantScope] = useState<GrantScope>("workspace");

  // 授予按作用域判定：项目/团队层看该层绑定是否至少有 project_admin；工作区层
  // 归所有者（服务端 require_can_grant 同口径），且不得超过所有者自身的访问级别。
  const roleForScope = (target: GrantScope): RoleV3 | null =>
    target === "workspace"
      ? role
      : target === "project"
        ? projectRole(roles, space.tenant, space.project)
        : tenantRole(roles, space.tenant);
  const mayGrantAt = (target: GrantScope): boolean =>
    target === "workspace"
      ? canManageMembers
      : roleAtLeast(roleForScope(target), "project_admin");
  const grantScopes = GRANT_SCOPES.filter((item) => mayGrantAt(item.id));
  // 状态里的 grantScope 可能已不可用（例如同一面板换了空间），回退到首个可授予层级。
  const activeScope =
    grantScopes.find((item) => item.id === grantScope)?.id ?? grantScopes[0]?.id ?? null;
  const actorRole = activeScope === null ? null : roleForScope(activeScope);
  const grantableRoles: readonly RoleV3[] =
    activeScope === null
      ? []
      : GRANT_ROLES[activeScope].filter((item) => roleAtLeast(actorRole, item));
  const grantRole = grantableRoles.includes(memberRole) ? memberRole : grantableRoles[0] ?? null;
  const canGrant = grantRole !== null;

  const publishAction = useEnterpriseAction(notify);
  const grantAction = useEnterpriseAction(notify);
  const revokeAction = useEnterpriseAction(notify);
  const tokenAction = useEnterpriseAction(notify);
  const revokeTokenAction = useEnterpriseAction(notify);
  const mapAction = useEnterpriseAction(notify);

  const [tokenSubject, setTokenSubject] = useState("service:");
  const [tokenRole, setTokenRole] = useState<RoleV3>("developer");
  const [tokenTtlDays, setTokenTtlDays] = useState("90");
  const [issued, setIssued] = useState<ServiceTokenCreatedV3 | null>(null);
  const [tokenId, setTokenId] = useState("");
  const [legacyRunId, setLegacyRunId] = useState("");
  const [legacyNote, setLegacyNote] = useState("");

  // 与服务端 ServiceTokenRequest 对齐：300s ≤ ttl ≤ 365d。
  const ttlSeconds = Math.round(Number(tokenTtlDays) * 86400);
  const ttlValid =
    Number.isFinite(ttlSeconds) && ttlSeconds >= 300 && ttlSeconds <= 365 * 86400;
  const tokenSubjectValid = tokenSubject.trim().length > "service:".length;

  const onToggleVisibility = async () => {
    const next: VisibilityV3 = visibility === "shared" ? "private" : "shared";
    const ok = await publishAction.run(async () => {
      const result = await client.setVisibility({
        tenant: space.tenant,
        project: space.project,
        workspace: space.workspace,
        visibility: next,
      });
      return `Workspace visibility: ${result.detail}`;
    });
    if (ok) {
      onChanged();
    }
  };

  const onGrant = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const targetScope = activeScope;
    const targetRole = grantRole;
    if (targetScope === null || targetRole === null) {
      return;
    }
    const scopeLabel =
      targetScope === "workspace"
        ? `${space.tenant}/${space.project}/${space.workspace}`
        : targetScope === "project"
          ? `${space.tenant}/${space.project}`
          : space.tenant;
    const ok = await grantAction.run(async () => {
      const result = await client.grantMembership({
        subject: memberSubject.trim(),
        tenant: space.tenant,
        project: targetScope === "tenant" ? null : space.project,
        workspace: targetScope === "workspace" ? space.workspace : null,
        role: targetRole,
      });
      return `Membership ${result.detail}: ${memberSubject.trim()} at ${scopeLabel}`;
    });
    if (ok) {
      setMemberSubject("");
      members.refresh();
      // 项目层/团队层授予不会出现在工作区成员表里，但会话角色会变，必须刷新。
      onChanged();
    }
  };

  const onRevoke = async (target: string) => {
    const ok = await revokeAction.run(async () => {
      const result = await client.revokeMembership({
        subject: target,
        tenant: space.tenant,
        project: space.project,
        workspace: space.workspace,
      });
      return `Membership ${result.detail}: ${target}`;
    });
    if (ok) {
      members.refresh();
    }
  };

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
      <Panel
        title="Workspace visibility"
        hint={`${scope} · visibility only changes what other project members can read.`}
        actions={
          <button
            type="button"
            className="button"
            onClick={() => {
              void onToggleVisibility();
            }}
            disabled={!canPublish || publishAction.pending}
            title={
              canPublish
                ? "Toggle the workspace visibility"
                : "Only the workspace owner can change visibility"
            }
          >
            {publishAction.pending
              ? "Updating…"
              : visibility === "shared"
                ? "Make private"
                : "Publish to project"}
          </button>
        }
      >
        <dl className="kv">
          <dt>Owner</dt>
          <dd className="mono">{view?.owner ?? "unknown"}</dd>
          <dt>Visibility</dt>
          <dd>
            <span className={`badge ${visibility === "shared" ? "badge-warn" : "badge-muted"}`}>
              {visibility}
            </span>
          </dd>
          <dt>Your effective role</dt>
          <dd>{role ?? "none"}</dd>
        </dl>
        <p className="muted">
          Private workspaces stay readable only to their owner and explicit members, even for tenant
          administrators. Publishing exposes RTL, logs and artifacts to the project.
        </p>
        {publishAction.error ? <p className="inline-error">{publishAction.error}</p> : null}
      </Panel>

      <Panel
        title="Members"
        hint="The table lists workspace rows; new grants may target workspace, project or tenant scope. Roles inherit tenant → project → workspace; IdP group rows refresh at login."
        actions={
          <button
            type="button"
            className="button"
            onClick={members.refresh}
            disabled={members.loading}
          >
            {members.loading ? "Loading…" : "Refresh"}
          </button>
        }
      >
        {members.error ? <p className="inline-error">{errorMessage(members.error)}</p> : null}
        {!members.error && members.data === null ? (
          <p className="muted">{members.loading ? "Loading members…" : "No member data."}</p>
        ) : null}
        {members.data !== null && members.data.items.length === 0 ? (
          <p className="muted">No explicit membership rows for this workspace.</p>
        ) : null}
        {members.data !== null && members.data.items.length > 0 ? (
          <div className="table-scroll">
            <table className="table table-compact">
              <thead>
                <tr>
                  <th>Subject</th>
                  <th>Role</th>
                  <th>Source</th>
                  <th>Scope</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {members.data.items.map((item) => {
                  const fromIdp = item.source === "idp_group";
                  return (
                    <tr key={`${item.scope_key}:${item.subject}`}>
                      <td className="mono">{item.subject}</td>
                      <td>
                        <span className="badge badge-info">{item.role}</span>
                      </td>
                      <td className="muted">{item.source}</td>
                      <td className="mono muted">{item.scope_key}</td>
                      <td>
                        <button
                          type="button"
                          className="link-button"
                          disabled={!canGrantRow(item.subject) || fromIdp || revokeAction.pending}
                          title={
                            fromIdp
                              ? "IdP group mappings are refreshed at login and cannot be revoked here"
                              : canManageMembers
                                ? "Remove this membership"
                                : item.subject === subject
                                  ? "Remove your own membership"
                                  : "Only the workspace owner manages other members"
                          }
                          onClick={() => {
                            void onRevoke(item.subject);
                          }}
                        >
                          Revoke
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        ) : null}
        {revokeAction.error ? <p className="inline-error">{revokeAction.error}</p> : null}

        <form className="token-form" onSubmit={(event) => void onGrant(event)}>
          <label>
            Subject
            <input
              value={memberSubject}
              onChange={(event) => setMemberSubject(event.target.value)}
              placeholder="user:alice"
              spellCheck={false}
              disabled={!canGrant}
            />
          </label>
          <label>
            Grant at
            <select
              value={activeScope ?? ""}
              onChange={(event) => setGrantScope(event.target.value as GrantScope)}
              disabled={!canGrant}
            >
              {grantScopes.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.label}
                </option>
              ))}
            </select>
          </label>
          <label>
            Role
            <select
              value={grantRole ?? ""}
              onChange={(event) => setMemberRole(event.target.value as RoleV3)}
              disabled={!canGrant}
            >
              {grantableRoles.map((item) => (
                <option key={item} value={item}>
                  {item}
                </option>
              ))}
            </select>
          </label>
          <button
            type="submit"
            className="button"
            disabled={
              !canGrant || grantRole === null || grantAction.pending || memberSubject.trim() === ""
            }
          >
            {grantAction.pending ? "Granting…" : "Grant"}
          </button>
        </form>
        {canGrant ? (
          <p className="muted">
            The workspace owner grants workspace rows up to their own access level; project and
            tenant rows need project_admin at that scope and inherit down here without appearing in
            the table above, which lists workspace rows only. You can never grant a role higher
            than your own; tenant-wide grants need tenant_admin.
          </p>
        ) : (
          <p className="muted">
            Workspace rows are managed by the workspace owner; project and tenant grants need
            project_admin at that scope. Subjects must be user:/service: identifiers. You can
            always remove your own membership.
          </p>
        )}
        {grantAction.error ? <p className="inline-error">{grantAction.error}</p> : null}
      </Panel>

      <Panel
        title="Service tokens"
        hint="The token value is shown once; the server keeps only a hash. Issuing and revoking need the workspace owner or a project admin."
      >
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
            {tokenAction.pending ? "Issuing…" : "Issue token"}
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
            {revokeTokenAction.pending ? "Revoking…" : "Revoke token"}
          </button>
        </form>
        <p className="muted">
          Token ids are not listable through the API. Keep the id returned at issue time to revoke
          the token.
        </p>
        {revokeTokenAction.error ? <p className="inline-error">{revokeTokenAction.error}</p> : null}
      </Panel>

      <Panel
        title="Legacy run mappings"
        hint="A v2 run becomes visible to this workspace's canvas only after it is mapped here."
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
            {mapAction.pending ? "Mapping…" : "Map run"}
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
    </>
  );
}
