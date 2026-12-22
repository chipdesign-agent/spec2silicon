"""Run 委托在提交事务中冻结，执行时重验；不持有浏览器或 IdP Token。"""

from __future__ import annotations

from datetime import UTC, datetime
import os
from functools import cached_property

from app.errors import AuthenticationError
from app.persistence.identity_directory import IdentityRepository
from app.persistence.identity_store import MySQLDirectory, MySQLServiceTokenStore
from app.security.auth_mode import AuthMode, local_subject, parse_auth_mode
from app.security.authorization import Action, AuthorizationService
from app.security.identity import Principal, PrincipalKind, RoleBinding
from app.security.scope import ResourceScope


def delegation(identity, scope: ResourceScope) -> dict:
    return {"subject": identity.principal.subject, "scope": scope.model_dump(mode="json"),
            "kind": identity.principal.kind.value, "token_id": identity.credential_id,
            "method": identity.auth_method or identity.via}


class ExecutionAuthorizationGate:
    def __init__(self, database, *, mode: AuthMode | None = None) -> None:
        self.mode = mode or parse_auth_mode(os.environ.get("CDA_AUTH_MODE"))
        self._database = database

    # Read-only history and route registration must not start execution services.
    @cached_property
    def repository(self) -> IdentityRepository:
        return IdentityRepository(self._database)

    @cached_property
    def tokens(self) -> MySQLServiceTokenStore:
        return MySQLServiceTokenStore(self._database)

    @cached_property
    def authz(self) -> AuthorizationService:
        return AuthorizationService(MySQLDirectory(self._database))

    def check(self, run_id: str, scope: ResourceScope) -> None:
        with self.repository.transaction() as tx:
            document = tx.get("executions", run_id)
            self._validate(tx, document, scope, run_id, (Action.CREATE_RUN,))

    def check_orfs(self, document: dict | None, scope: ResourceScope,
                   run_id: str, actor: str) -> None:
        if not isinstance(document, dict) or document.get("subject") != actor:
            raise AuthenticationError("物理运行缺少匹配的执行委托，请重新提交")
        with self.repository.transaction() as tx:
            self._validate(tx, document, scope, run_id, (Action.CREATE_RUN, Action.DOWNLOAD_ARTIFACT))

    def _validate(self, tx, document: dict | None, scope: ResourceScope, run_id: str,
                  actions: tuple[Action, ...]) -> None:
        if not document or document.get("scope") != scope.model_dump(mode="json"):
            raise AuthenticationError("Run 缺少有效的冻结执行委托")
        subject = document.get("subject")
        if not isinstance(subject, str):
            raise AuthenticationError("执行委托缺少主体")
        if document.get("kind") == PrincipalKind.USER.value:
            user = tx.get("users", subject)
            development = (subject == local_subject(self.mode)
                           and document.get("method") in {"development", "local", "experiment"})
            if ((not user and not development)
                    or (user and (not user.get("enabled") or user.get("must_change_password")))):
                raise AuthenticationError("执行主体不存在、已停用或需要修改密码")
            principal = self.authz.principal(subject, kind=PrincipalKind.USER)
        elif document.get("kind") == PrincipalKind.SERVICE.value and document.get("token_id"):
            found = self.tokens.get_with_scope(document["token_id"], connection=tx.connection)
            if not found:
                raise AuthenticationError("执行委托服务令牌不存在")
            record, token_scope = found
            metadata = tx.get("tokens", record.token_id, lock=True)
            if (token_scope != scope or record.token_id != document["token_id"]
                    or record.subject != subject or record.revoked_at is not None
                    or record.expires_at <= datetime.now(UTC)
                    or (metadata and not metadata.get("enabled", True))):
                raise AuthenticationError("执行委托服务令牌已失效")
            principal = Principal(subject=subject, kind=PrincipalKind.SERVICE, issuer="service-token",
                                  bindings=(RoleBinding(scope=token_scope, role=record.role),))
        else:
            raise AuthenticationError("执行委托类型或凭据无效")
        for action in actions:
            self.authz.require_executable_workspace(principal, scope, action, target_type="run", target_id=run_id)


def experiment_delegation(actor: str, scope: ResourceScope) -> dict:
    """Durable experiments are user-only and retain their original actor."""
    return {"subject": actor, "scope": scope.model_dump(mode="json"),
            "kind": PrincipalKind.USER.value, "method": "experiment"}
