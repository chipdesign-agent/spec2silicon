"""2 用户 x 2 工作区：private/shared 的读、写、执行语义（Phase 1）。

对照五条硬性要求逐条取证：

* R1 private 只有 owner（或显式 break-glass）可读；
* R2 shared 对项目成员可读；
* R3 shared 不等于写权限；
* R4 shared 不等于执行权限；
* R5 管理员角色不自动突破 private 隔离。

所有断言都走真实 FastAPI + 真实 ``AuthorizationService`` + 一次性 MySQL/MinIO，
不 mock 权限判定，也不放宽任何门槛。
"""

from __future__ import annotations

import json
from contextlib import contextmanager
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api.v3.app import create_v3_app
from app.api.v3.config import EnterpriseSettings
from app.api.v3.ide_contract import IDE_MEDIA_TYPE
from app.design.asset_service import DraftAssetService
from app.design.store import DesignStore
from app.errors import AccessDeniedError, ResourceNotFoundError
from app.persistence.identity_store import MySQLDirectory, MySQLSessionStore
from app.persistence.space_store import SpaceAdminStore
from app.security.auth_mode import AuthMode
from app.security.authorization import Action, AuthorizationService, WorkspaceVisibility
from app.security.identity import PrincipalKind
from app.security.scope import ResourceScope, Role
from app.security.session import SessionService
from tests.integration.test_design_lifecycle_mysql import _body, _record
from tests.integration.test_draft_assets_mysql import adopt
from tests.support.unified_mysql import isolated_unified_storage

pytestmark = pytest.mark.storage_docker

TENANT, PROJECT = "wsv", "p"
#: 三个独立主体：两个普通用户各拥有一个工作区，外加一名团队管理员。
OWNER = "user:ws-owner"
PEER = "user:ws-peer"
ADMIN = "user:ws-admin"
CURSOR_KEY = b"ws-share-test-key-0123456789abcdef"
#: 提交执行用的占位 revision：只需要通过请求体校验，授权在落库之前完成。
FAKE_REVISION = "0" * 32


@pytest.fixture(scope="module")
def storage(tmp_path_factory):
    with isolated_unified_storage(tmp_path_factory.mktemp("ws-share"), ready_ledger=True) as opened:
        spaces = SpaceAdminStore(opened.database)
        spaces.create_tenant(TENANT, "visibility test tenant")
        spaces.create_project(TENANT, PROJECT, "visibility test project")
        yield opened


def spaces_of(storage) -> SpaceAdminStore:
    return SpaceAdminStore(storage.database)


def new_workspace(storage, owner: str, label: str) -> ResourceScope:
    """建一个默认私有的个人工作区，并给所有者一条工作区级 developer 绑定。"""

    workspace = f"ws{label}{uuid4().hex[:8]}"
    scope = spaces_of(storage).create_workspace(TENANT, PROJECT, workspace, owner, f"{label} space")
    spaces_of(storage).upsert_membership(owner, scope, Role.DEVELOPER)
    return scope


def new_design(storage, scope: ResourceScope) -> str:
    """在账本里落一份带双草稿的设计，避开与授权无关的创建路径噪声。"""

    design_id = uuid4().hex
    record = DesignStore(storage.database).create(_record(design_id, scope), draft=_body(design_id))
    adopt(DraftAssetService(storage.database, storage.artifacts), scope, record)
    return design_id


@contextmanager
def client_as(storage, subject: str):
    """完整 v3 应用 + 真实本地会话；身份每次请求按目录当前成员关系重新装配。"""

    directory = MySQLDirectory(storage.database)
    authz = AuthorizationService(directory)
    sessions = SessionService(MySQLSessionStore(storage.database))
    issued = sessions.issue(authz.principal(subject, kind=PrincipalKind.USER, issuer="local"))
    app = create_v3_app(
        settings=EnterpriseSettings(auth_mode=AuthMode.LOCAL_TOKEN,
                                    unified_scratch_image_id="sha256:" + "a" * 64,
                                    ide_cursor_key=CURSOR_KEY),
        database=storage.database, artifacts=storage.artifacts, bind_host="127.0.0.1",
    )
    with TestClient(app) as client:
        client.cookies.set("cda_session", issued.token)
        client.headers.update({"Accept": IDE_MEDIA_TYPE, "X-CSRF-Token": issued.csrf_token})
        yield client


def root(scope: ResourceScope) -> str:
    return f"/api/v3/workspaces/{scope.tenant}/{scope.project}/{scope.workspace}"


def design_root(scope: ResourceScope, design_id: str) -> str:
    return f"{root(scope)}/designs/{design_id}"


def world(storage):
    """owner 的工作区 + 一份设计；peer 只拿到项目级 developer（真实项目成员）。"""

    scope = new_workspace(storage, OWNER, "o")
    design_id = new_design(storage, scope)
    spaces_of(storage).upsert_membership(
        PEER, ResourceScope.project_scope(TENANT, PROJECT), Role.DEVELOPER
    )
    return scope, design_id


def run_body(client, scope: ResourceScope, design_id: str):
    return client.post(
        design_root(scope, design_id) + "/runs",
        json={"profile": "simulation", "profile_version": 1, "design_revision_id": FAKE_REVISION},
        headers={"Idempotency-Key": f"peer-{uuid4().hex[:12]}"},
    )


def grant(client, target: str, scope: ResourceScope, role: Role):
    """走真实的普通成员授权接口，不直接写 store：P0 要封的就是这条入口。"""

    return client.post(
        "/api/v3/memberships",
        json={
            "subject": target, "tenant": scope.tenant, "project": scope.project,
            "workspace": scope.workspace, "role": role.value,
        },
    )


def revoke(client, target: str, scope: ResourceScope):
    return client.delete(
        "/api/v3/memberships",
        params={
            "subject": target, "tenant": scope.tenant, "project": scope.project,
            "workspace": scope.workspace,
        },
    )


def bound_role(storage, target: str, scope: ResourceScope) -> str | None:
    """结论只认库里的绑定行，不接受接口回执作为证据。"""

    with storage.database.connection() as conn:
        row = storage.database.fetch_one(
            conn, "SELECT role FROM platform_memberships WHERE subject=%s AND scope_key=%s",
            (target, scope.scope_key),
        )
    return None if row is None else str(row["role"])


def shared_world(storage, *, admin_role: Role = Role.PROJECT_ADMIN):
    """owner 的共享工作区 + 一名项目/租户管理员；与 ``world`` 同样每次新建空间。"""

    scope, design_id = world(storage)
    spaces_of(storage).set_workspace_visibility(scope, WorkspaceVisibility.SHARED)
    parent = (
        ResourceScope.tenant_scope(TENANT)
        if admin_role is Role.TENANT_ADMIN
        else ResourceScope.project_scope(TENANT, PROJECT)
    )
    spaces_of(storage).upsert_membership(ADMIN, parent, admin_role)
    return scope, design_id


# ------------------------------------------------------------------ R1 / R5：读取隔离


def test_private_workspace_blocks_peer_reads(storage) -> None:
    scope, design_id = world(storage)
    with client_as(storage, PEER) as peer:
        assert peer.get(f"{root(scope)}/designs").status_code == 404
        assert peer.get(design_root(scope, design_id)).status_code == 404
        assert peer.get(design_root(scope, design_id) + "/draft").status_code == 404
        assert peer.get(f"{root(scope)}/overview").status_code == 404
        assert peer.get(f"{root(scope)}/runs").status_code == 404


def test_private_workspace_blocks_admin_reads(storage) -> None:
    """R5：团队管理员不因角色自动看到他人私有工作区内容。"""

    scope, design_id = world(storage)
    spaces_of(storage).upsert_membership(ADMIN, ResourceScope.tenant_scope(TENANT), Role.TENANT_ADMIN)
    with client_as(storage, OWNER) as owner, client_as(storage, ADMIN) as admin:
        draft = owner.get(design_root(scope, design_id) + "/draft")
        assert draft.status_code == 200, draft.text
        assert admin.get(f"{root(scope)}/designs").status_code == 404
        assert admin.get(design_root(scope, design_id) + "/draft").status_code == 404
        assert admin.get(f"{root(scope)}/overview").status_code == 404
        # 写请求也要同一结论：不能因为“看得见 URL”就区分出存在与不存在。
        assert admin.put(design_root(scope, design_id) + "/draft", json=draft.json()["draft"],
                         headers={"If-Match": draft.headers["ETag"]}).status_code == 404


def test_owner_reads_own_private_workspace(storage) -> None:
    scope, design_id = world(storage)
    with client_as(storage, OWNER) as owner:
        assert owner.get(f"{root(scope)}/designs").status_code == 200
        assert owner.get(design_root(scope, design_id) + "/draft").status_code == 200
        assert owner.get(f"{root(scope)}/overview").status_code == 200


# ------------------------------------------------------------------ R2：shared 可读


def test_shared_workspace_is_readable_by_project_peer(storage) -> None:
    scope, design_id = world(storage)
    spaces_of(storage).set_workspace_visibility(scope, WorkspaceVisibility.SHARED)
    with client_as(storage, PEER) as peer:
        assert peer.get(f"{root(scope)}/designs").status_code == 200
        got = peer.get(design_root(scope, design_id) + "/draft")
        assert got.status_code == 200, got.text
        assert peer.get(f"{root(scope)}/overview").status_code == 200
        assert peer.get(f"{root(scope)}/runs").status_code == 200


def test_shared_workspace_is_discoverable_in_space_list(storage) -> None:
    """读语义必须闭环：能读的工作区要出现在空间列表里，否则 shared 只能靠猜 ID。"""

    scope, _ = world(storage)
    spaces_of(storage).set_workspace_visibility(scope, WorkspaceVisibility.SHARED)
    with client_as(storage, PEER) as peer:
        listing = peer.get("/api/v3/spaces").json()["items"]
        entries = {item["workspace"]: item for item in listing if item["workspace"]}
        assert scope.workspace in entries, "shared 工作区对项目成员不可发现"
        entry = entries[scope.workspace]
        assert entry["visibility"] == "shared" and entry["owner"] == OWNER
        assert entry["role"] == "viewer", "共享只给只读身份，不能顺手报成 developer"


def test_private_workspace_is_not_discoverable(storage) -> None:
    scope, _ = world(storage)
    with client_as(storage, PEER) as peer:
        listing = peer.get("/api/v3/spaces").json()["items"]
        assert scope.workspace not in {item["workspace"] for item in listing if item["workspace"]}


def test_switching_back_to_private_restores_isolation(storage) -> None:
    scope, design_id = world(storage)
    spaces_of(storage).set_workspace_visibility(scope, WorkspaceVisibility.SHARED)
    with client_as(storage, PEER) as peer:
        assert peer.get(design_root(scope, design_id) + "/draft").status_code == 200
        spaces_of(storage).set_workspace_visibility(scope, WorkspaceVisibility.PRIVATE)
        assert peer.get(design_root(scope, design_id) + "/draft").status_code == 404
        assert peer.get("/api/v3/spaces").json()["items"] is not None


# ------------------------------------------------------------------ R3：shared 不授予写


def test_shared_visibility_does_not_grant_design_write(storage) -> None:
    scope, design_id = world(storage)
    spaces_of(storage).set_workspace_visibility(scope, WorkspaceVisibility.SHARED)
    with client_as(storage, OWNER) as owner, client_as(storage, PEER) as peer:
        draft = owner.get(design_root(scope, design_id) + "/draft")
        assert draft.status_code == 200, draft.text
        blocked = peer.put(design_root(scope, design_id) + "/draft", json=draft.json()["draft"],
                           headers={"If-Match": draft.headers["ETag"]})
        assert blocked.status_code == 403, blocked.text
        assert blocked.json()["code"] == "ACCESS_DENIED"
        created = peer.post(root(scope) + "/designs",
                            json={"design_key": "peerintrude", "top_module": "fifo"},
                            headers={"Accept": "application/json"})
        assert created.status_code == 403, created.text
        # 读得到不等于改得动：草稿 head 必须原地不动。
        assert owner.get(design_root(scope, design_id) + "/draft").headers["ETag"] == draft.headers["ETag"]


def test_shared_visibility_does_not_grant_verification_task(storage) -> None:
    scope, design_id = world(storage)
    spaces_of(storage).set_workspace_visibility(scope, WorkspaceVisibility.SHARED)
    with client_as(storage, PEER) as peer:
        blocked = peer.post(design_root(scope, design_id) + "/tasks",
                            json={"task_key": "peer-task", "name": "peer task"})
        assert blocked.status_code == 403, blocked.text


# ------------------------------------------------------------------ R4：shared 不授予执行


def test_shared_visibility_does_not_grant_run_submission(storage) -> None:
    scope, design_id = world(storage)
    spaces_of(storage).set_workspace_visibility(scope, WorkspaceVisibility.SHARED)
    with client_as(storage, PEER) as peer:
        blocked = run_body(peer, scope, design_id)
        assert blocked.status_code == 403, blocked.text
        assert blocked.json()["code"] == "ACCESS_DENIED"


def test_no_run_row_is_created_by_refused_submission(storage) -> None:
    """被拒的提交必须在写库之前返回：不能留下半条 run。"""

    scope, design_id = world(storage)
    spaces_of(storage).set_workspace_visibility(scope, WorkspaceVisibility.SHARED)
    with client_as(storage, PEER) as peer:
        assert run_body(peer, scope, design_id).status_code == 403
    with storage.database.connection() as conn:
        row = storage.database.fetch_one(
            conn, "SELECT COUNT(*) AS total FROM platform_unified_runs WHERE scope_key=%s",
            (scope.scope_key,),
        )
    assert row is not None and int(row["total"]) == 0


# ------------------------------------------------------------------ 归属与既有权限不回退


def test_visibility_change_does_not_move_ownership(storage) -> None:
    scope, _ = world(storage)
    spaces_of(storage).set_workspace_visibility(scope, WorkspaceVisibility.SHARED)
    resolved = spaces_of(storage).resolve_workspace(scope.tenant, scope.project, scope.workspace)
    assert resolved == scope, "可见性切换不得改变工作区归属"
    with storage.database.connection() as conn:
        row = storage.database.fetch_one(
            conn, "SELECT owner_subject FROM platform_workspaces "
                  "WHERE tenant_id=%s AND project_id=%s AND workspace_id=%s",
            (scope.tenant, scope.project, scope.workspace),
        )
    assert row is not None and str(row["owner_subject"]) == OWNER


def test_peer_keeps_full_rights_in_own_workspace(storage) -> None:
    """收紧 shared 写权限不能误伤：成员在自己的工作区里照常可写可建。"""

    peer_scope = new_workspace(storage, PEER, "p")
    design_id = new_design(storage, peer_scope)
    with client_as(storage, PEER) as peer:
        draft = peer.get(design_root(peer_scope, design_id) + "/draft")
        assert draft.status_code == 200, draft.text
        saved = peer.put(design_root(peer_scope, design_id) + "/draft", json=draft.json()["draft"],
                         headers={"If-Match": draft.headers["ETag"]})
        assert saved.status_code == 200, saved.text
        created = peer.post(root(peer_scope) + "/designs",
                            json={"design_key": "peerown", "top_module": "fifo"},
                            headers={"Accept": "application/json"})
        assert created.status_code == 201, created.text


def test_explicit_workspace_membership_grants_write(storage) -> None:
    """明确授权走的是成员绑定，而不是 shared 标记本身。"""

    scope, design_id = world(storage)
    spaces_of(storage).set_workspace_visibility(scope, WorkspaceVisibility.SHARED)
    spaces_of(storage).upsert_membership(PEER, scope, Role.DEVELOPER)
    with client_as(storage, OWNER) as owner, client_as(storage, PEER) as peer:
        draft = owner.get(design_root(scope, design_id) + "/draft")
        saved = peer.put(design_root(scope, design_id) + "/draft", json=draft.json()["draft"],
                         headers={"If-Match": draft.headers["ETag"]})
        assert saved.status_code == 200, saved.text


def test_workspace_viewer_binding_does_not_grant_write(storage) -> None:
    """即使项目级能继承到 developer，工作区直接绑定只有 viewer 也不能写。"""

    scope, design_id = world(storage)
    spaces_of(storage).set_workspace_visibility(scope, WorkspaceVisibility.SHARED)
    spaces_of(storage).upsert_membership(PEER, scope, Role.VIEWER)
    with client_as(storage, OWNER) as owner, client_as(storage, PEER) as peer:
        draft = owner.get(design_root(scope, design_id) + "/draft")
        assert peer.get(design_root(scope, design_id) + "/draft").status_code == 200
        blocked = peer.put(design_root(scope, design_id) + "/draft", json=draft.json()["draft"],
                           headers={"If-Match": draft.headers["ETag"]})
        assert blocked.status_code == 403, blocked.text


def test_shared_visibility_does_not_grant_registry_or_asset_writes(storage) -> None:
    """门槛高于 developer 的写动作同样不得由可见性代授，但绑定后仍可达。"""

    scope, _ = world(storage)
    spaces_of(storage).set_workspace_visibility(scope, WorkspaceVisibility.SHARED)
    spaces_of(storage).upsert_membership(
        ADMIN, ResourceScope.project_scope(TENANT, PROJECT), Role.PROJECT_ADMIN
    )
    authz = AuthorizationService(MySQLDirectory(storage.database))
    admin = authz.principal(ADMIN, kind=PrincipalKind.USER, issuer="local")
    resolved = spaces_of(storage).resolve_workspace(scope.tenant, scope.project, scope.workspace)
    for action in (Action.MANAGE_REGISTRY, Action.MANAGE_ASSETS):
        with pytest.raises(AccessDeniedError):
            authz.authorize(admin, resolved, action, request_id=f"shared-{action.value}")
    # 加一条工作区级直接绑定后即放行：证明门槛是降到该层可达上限，而不是只许所有者。
    spaces_of(storage).upsert_membership(ADMIN, resolved, Role.DEVELOPER)
    granted = AuthorizationService(MySQLDirectory(storage.database))
    principal = granted.principal(ADMIN, kind=PrincipalKind.USER, issuer="local")
    decision = granted.authorize(principal, resolved, Action.MANAGE_REGISTRY, request_id="shared-granted")
    assert decision.action is Action.MANAGE_REGISTRY


def test_private_break_glass_allows_read_but_not_write(storage) -> None:
    """显式开启 private 特批时：可读，但仍然不可写、不可执行。"""

    scope, _ = world(storage)
    spaces_of(storage).upsert_membership(ADMIN, ResourceScope.tenant_scope(TENANT), Role.TENANT_ADMIN)
    directory = MySQLDirectory(storage.database)
    read_only = AuthorizationService(directory, allow_private_break_glass=True)
    principal = read_only.principal(ADMIN, kind=PrincipalKind.USER, issuer="local")
    resolved = spaces_of(storage).resolve_workspace(scope.tenant, scope.project, scope.workspace)
    assert read_only.authorize(principal, resolved, Action.READ, request_id="bg-0").action is Action.READ
    with pytest.raises(AccessDeniedError):
        read_only.authorize(principal, resolved, Action.EDIT_DESIGN, request_id="bg-1")
    with pytest.raises(AccessDeniedError):
        read_only.require_executable_workspace(principal, resolved, Action.CREATE_RUN, request_id="bg-2")
    # 默认关闭时连读都拿不到：break-glass 必须是显式决定，而不是管理员角色的副产品。
    strict = AuthorizationService(directory)
    strict_principal = strict.principal(ADMIN, kind=PrincipalKind.USER, issuer="local")
    with pytest.raises(ResourceNotFoundError):
        strict.authorize(strict_principal, resolved, Action.READ, request_id="bg-3")


# ------------------------------------------------------------------ Phase 1.1 / P0：成员授权不得提权


def test_project_admin_cannot_self_grant_workspace_membership(storage) -> None:
    """普通成员授权接口不能给自己升权：拒绝后写权仍不存在。"""

    scope, design_id = shared_world(storage)
    with client_as(storage, OWNER) as owner:
        draft = owner.get(design_root(scope, design_id) + "/draft")
        assert draft.status_code == 200, draft.text
    with client_as(storage, ADMIN) as admin:
        blocked = grant(admin, ADMIN, scope, Role.DEVELOPER)
        assert blocked.status_code == 403, blocked.text
        assert blocked.json()["code"] == "ACCESS_DENIED"
        # 重放同一请求不会因“已试过”而松动，也不会默默落地绑定。
        assert grant(admin, ADMIN, scope, Role.VIEWER).status_code == 403
        refused = admin.put(design_root(scope, design_id) + "/draft", json=draft.json()["draft"],
                            headers={"If-Match": draft.headers["ETag"]})
        assert refused.status_code == 403, refused.text
        assert admin.post(design_root(scope, design_id) + "/tasks",
                          json={"task_key": "admin-task", "name": "admin task"}).status_code == 403
        assert run_body(admin, scope, design_id).status_code == 403
    assert bound_role(storage, ADMIN, scope) is None


def test_project_admin_cannot_grant_membership_for_others(storage) -> None:
    """管理员可见共享空间 ≠ 可代所有者增减成员。"""

    scope, _ = shared_world(storage)
    with client_as(storage, ADMIN) as admin:
        for target, role in ((PEER, Role.DEVELOPER), (OWNER, Role.VIEWER)):
            blocked = grant(admin, target, scope, role)
            assert blocked.status_code == 403, f"{target}/{role.value}: {blocked.text}"
            assert blocked.json()["code"] == "ACCESS_DENIED"
        assert revoke(admin, OWNER, scope).status_code == 403
    assert bound_role(storage, PEER, scope) is None
    # 踢所有者必须无效：原先的绑定仍在原地。
    assert bound_role(storage, OWNER, scope) == Role.DEVELOPER.value


def test_tenant_admin_cannot_escape_owner_protection(storage) -> None:
    """R5 的成员面：租户管理员也不能绕过所有者管私人空间的成员表。"""

    scope, _ = shared_world(storage, admin_role=Role.TENANT_ADMIN)
    with client_as(storage, ADMIN) as admin:
        assert grant(admin, ADMIN, scope, Role.DEVELOPER).status_code == 403
        assert grant(admin, PEER, scope, Role.DEVELOPER).status_code == 403
        assert revoke(admin, OWNER, scope).status_code == 403
    assert bound_role(storage, ADMIN, scope) is None
    assert bound_role(storage, PEER, scope) is None
    assert bound_role(storage, OWNER, scope) == Role.DEVELOPER.value


def test_membership_changes_on_private_workspace_are_404(storage) -> None:
    """不可见即不可探测：私有空间的成员入口统一 404，不区分“不存在”与“无权”。"""

    scope, _ = world(storage)
    spaces_of(storage).upsert_membership(
        ADMIN, ResourceScope.tenant_scope(TENANT), Role.TENANT_ADMIN
    )
    with client_as(storage, ADMIN) as admin:
        for attempt in (
            grant(admin, ADMIN, scope, Role.DEVELOPER),
            grant(admin, PEER, scope, Role.DEVELOPER),
            revoke(admin, OWNER, scope),
        ):
            assert attempt.status_code == 404, attempt.text
            assert attempt.json()["code"] == "RESOURCE_NOT_FOUND"
    assert bound_role(storage, ADMIN, scope) is None
    assert bound_role(storage, PEER, scope) is None
    assert bound_role(storage, OWNER, scope) == Role.DEVELOPER.value


def test_owner_can_manage_members_and_it_unblocks_write(storage) -> None:
    """既定的所有者策略仍要可用：owner 不需要 project_admin 也能管理自己的成员。"""

    scope, design_id = shared_world(storage)
    with client_as(storage, OWNER) as owner, client_as(storage, PEER) as peer:
        assert grant(owner, PEER, scope, Role.DEVELOPER).status_code == 201
        draft = owner.get(design_root(scope, design_id) + "/draft")
        assert draft.status_code == 200, draft.text
        saved = peer.put(design_root(scope, design_id) + "/draft", json=draft.json()["draft"],
                         headers={"If-Match": draft.headers["ETag"]})
        assert saved.status_code == 200, saved.text
    assert bound_role(storage, PEER, scope) == Role.DEVELOPER.value


def test_self_revoke_removes_write_rights(storage) -> None:
    """自助退出是成员接口唯一允许的自改，且它只会降级。"""

    scope, design_id = world(storage)
    spaces_of(storage).set_workspace_visibility(scope, WorkspaceVisibility.SHARED)
    spaces_of(storage).upsert_membership(PEER, scope, Role.DEVELOPER)
    with client_as(storage, OWNER) as owner, client_as(storage, PEER) as peer:
        draft = owner.get(design_root(scope, design_id) + "/draft")
        assert draft.status_code == 200, draft.text
        assert peer.put(design_root(scope, design_id) + "/draft", json=draft.json()["draft"],
                        headers={"If-Match": draft.headers["ETag"]}).status_code == 200
        # 自助升级仍然被拒，自助退出可以：确认“自改”不是一条双向通道。
        assert grant(peer, PEER, scope, Role.PROJECT_ADMIN).status_code == 403
        assert revoke(peer, PEER, scope).status_code == 200
        refused = peer.put(design_root(scope, design_id) + "/draft", json=draft.json()["draft"],
                           headers={"If-Match": draft.headers["ETag"]})
        assert refused.status_code == 403, refused.text
    assert bound_role(storage, PEER, scope) is None
    assert bound_role(storage, OWNER, scope) == Role.DEVELOPER.value


def test_admin_creating_workspace_for_other_does_not_grant_control(storage) -> None:
    """“批量建空间”不是等价提权路径：代建后管理员既不能改可见性也不能塞成员。"""

    spaces_of(storage).upsert_membership(
        ADMIN, ResourceScope.project_scope(TENANT, PROJECT), Role.PROJECT_ADMIN
    )
    made = f"wsadm{uuid4().hex[:8]}"
    target = ResourceScope.workspace_scope(TENANT, PROJECT, made, PEER)
    with client_as(storage, ADMIN) as admin:
        created = admin.post(
            "/api/v3/workspaces",
            json={"tenant": TENANT, "project": PROJECT, "workspace": made,
                  "display_name": "admin 代建", "owner": PEER},
        )
        assert created.status_code == 201, created.text
        refused = admin.post(
            "/api/v3/workspaces/visibility",
            json={"tenant": TENANT, "project": PROJECT, "workspace": made, "visibility": "shared"},
        )
        assert refused.status_code == 403, refused.text
        assert grant(admin, ADMIN, target, Role.DEVELOPER).status_code == 404
    assert bound_role(storage, ADMIN, target) is None
    assert bound_role(storage, PEER, target) == Role.DEVELOPER.value


def test_membership_audit_records_operator_target_and_roles(storage) -> None:
    """变更必须可追溯：谁把谁从什么角色改到什么角色、资源归谁。"""

    scope, _ = shared_world(storage)
    with client_as(storage, ADMIN) as admin, client_as(storage, OWNER) as owner:
        assert grant(admin, ADMIN, scope, Role.DEVELOPER).status_code == 403
        assert grant(owner, PEER, scope, Role.VIEWER).status_code == 201
        assert revoke(owner, PEER, scope).status_code == 200
    with storage.database.connection() as conn:
        rows = storage.database.fetch_all(
            conn, "SELECT subject, target_type, target_id, outcome, reason, owner_subject,"
                  " scope_level, context_json FROM platform_audit"
                  " WHERE action='manage_members' AND scope_key=%s ORDER BY audit_id",
            (scope.scope_key,),
        )
    assert len(rows) == 3, [(str(r["subject"]), str(r["outcome"])) for r in rows]
    denied = [row for row in rows if str(row["outcome"]) == "denied"]
    assert [(str(r["subject"]), str(r["target_id"]), str(r["reason"])) for r in denied] == [
        (ADMIN, ADMIN, "self_privilege_escalation")
    ]
    notes = [json.loads(str(row["context_json"])) for row in rows if str(row["outcome"]) == "allowed"]
    assert [item["operation"] for item in notes] == ["grant", "revoke"]
    granted, removed = notes
    assert granted == {
        "operation": "grant", "grantee": PEER, "from_role": None, "to_role": Role.VIEWER.value,
        "resource_owner": OWNER, "scope_level": "workspace",
    }
    assert removed["from_role"] == Role.VIEWER.value and removed["to_role"] is None
    assert all(str(row["target_type"]) == "membership" and str(row["target_id"]) == PEER
               for row in rows if str(row["outcome"]) == "allowed")
    assert {str(row["owner_subject"]) for row in rows} == {OWNER}
    assert {str(row["scope_level"]) for row in rows} == {"workspace"}
