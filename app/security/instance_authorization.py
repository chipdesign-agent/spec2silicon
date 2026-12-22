"""实例管理授权不参与项目/工作区 RBAC 的角色继承。"""

from enum import StrEnum

from app.errors import AccessDeniedError, AuthenticationError


class InstanceAction(StrEnum):
    READ_IDENTITY = "read_identity"
    MANAGE_IDENTITY = "manage_identity"
    MANAGE_USERS = "manage_users"
    READ_AUTH_EVENTS = "read_auth_events"
    RECOVER = "recover"


class InstanceAuthorizationService:
    def __init__(self, identities) -> None:
        self.identities = identities

    def authorize(self, subject: str, session_hash: str, action: InstanceAction, *, recent: bool = False):
        try:
            return self.identities.require_admin(subject, session_hash, recent=recent,
                                                 recovery=action is InstanceAction.RECOVER)
        except (AuthenticationError, AccessDeniedError):
            with self.identities.repository.transaction() as tx:
                self.identities.audit(tx, action.value, subject, outcome="denied")
            raise
