"""空间发现与读取授权的一致性（Phase 1.2 / Stage B）。

Stage A 审计确认的缺陷：``list_spaces()`` 的成员查询不看可见性，``_spaces()`` 又会
把 ``principal.bindings`` 里缺失的作用域无中生有地补进列表，于是"曾经拿过一条直接
绑定、但工作区已转私有"的成员会在切换器里看见一个点进去处处 404 的条目。

因此本文件的每条用例都把两件事放在一起取证：

* **发现**：``/api/v3/spaces`` 与 ``/api/v3/auth/session`` 的 ``spaces``；
* **读取**：真实 designs / draft / overview 请求的结果码。

判据始终是"列表里出现的条目必须读得动，读不动的条目不得出现在列表里"，而不是
SQL 返回值。既有的 ``test_workspace_sharing_mysql.py`` 锁住写/执行隔离，本文件锁
发现侧，两者互为反向门：不放宽读取来迁就列表，也不收紧列表来掩盖读取。

真实 FastAPI + 真实 ``AuthorizationService`` + 一次性 MySQL/MinIO，不 mock 权限判定。
"""

from __future__ import annotations

from contextlib import contextmanager
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api.v3.app import create_v3_app
from app.api.v3.config import EnterpriseSettings
from app.api.v3.ide_contract import IDE_MEDIA_TYPE
from app.design.asset_service import DraftAssetService
from app.design.store import DesignStore
from app.errors import ResourceNotFoundError
from app.persistence.identity_store import MySQLDirectory, MySQLSessionStore
from app.persistence.space_store import SpaceAdminStore
from app.security.auth_mode import AuthMode
from app.security.authorization import AuthorizationService, WorkspaceVisibility
from app.security.identity import PrincipalKind
from app.security.scope import ResourceScope, Role
from app.security.session import SessionService
from tests.integration.test_design_lifecycle_mysql import _body, _record
from tests.integration.test_draft_assets_mysql import adopt
from tests.support.unified_mysql import isolated_unified_storage

pytestmark = pytest.mark.storage_docker

TENANT, PROJECT = "wdv", "p"
#: 四个互不重叠的主体：两个各自拥有工作区的用户、一名团队管理员、一名无关成员。
OWNER = "user:wd-owner"
PEER = "user:wd-peer"
ADMIN = "user:wd-admin"
STRANGER = "user:wd-stranger"
CURSOR_KEY = b"wd-discovery-key-0123456789abcdef"


@pytest.fixture(scope="module")
def storage(tmp_path_factory):
    with isolated_unified_storage(tmp_path_factory.mktemp("wd-discover"), ready_ledger=True) as opened:
        spaces = SpaceAdminStore(opened.database)
        spaces.create_tenant(TENANT, "discovery test tenant")
        spaces.create_project(TENANT, PROJECT, "discovery test project")
        yield opened


def spaces_of(storage) -> SpaceAdminStore:
    return SpaceAdminStore(storage.database)


def new_workspace(storage, owner: str, label: str) -> ResourceScope:
    """默认私有的个人工作区，所有者持有一条工作区级 developer 绑定。"""

    workspace = f"wd{label}{uuid4().hex[:8]}"
    scope = spaces_of(storage).create_workspace(TENANT, PROJECT, workspace, owner, f"{label} space")
    spaces_of(storage).upsert_membership(owner, scope, Role.DEVELOPER)
    return scope


def new_design(storage, scope: ResourceScope) -> str:
    design_id = uuid4().hex
    record = DesignStore(storage.database).create(_record(design_id, scope), draft=_body(design_id))
    adopt(DraftAssetService(storage.database, storage.artifacts), scope, record)
    return design_id


def bind(storage, subject: str, scope: ResourceScope, role: Role) -> None:
    """直接写绑定：用于构造"绕过可见性也要给一条绑定"的场景（等价于 DBA 操作）。"""

    spaces_of(storage).upsert_membership(subject, scope, role)


@contextmanager
def client_as(storage, subject: str, *, break_glass: bool = False):
    """完整 v3 应用 + 真实本地会话；身份每次请求按目录当前绑定重新装配。"""

    directory = MySQLDirectory(storage.database)
    authz = AuthorizationService(directory, allow_private_break_glass=break_glass)
    sessions = SessionService(MySQLSessionStore(storage.database))
    issued = sessions.issue(authz.principal(subject, kind=PrincipalKind.USER, issuer="local"))
    app = create_v3_app(
        settings=EnterpriseSettings(auth_mode=AuthMode.LOCAL_TOKEN,
                                    unified_scratch_image_id="sha256:" + "a" * 64,
                                    ide_cursor_key=CURSOR_KEY,
                                    allow_private_break_glass=break_glass),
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


def listed(client, workspace: str) -> dict | None:
    """``/api/v3/spaces`` 里的条目；按 workspace id 取，避免与本模块其他用例串味。"""

    items = client.get("/api/v3/spaces").json()["items"]
    return next((item for item in items if item["workspace"] == workspace), None)


def session_listed(client, workspace: str) -> dict | None:
    """/api/v3/auth/session 的 spaces：与列表端点必须同源，不能被绑定再次补回。"""

    items = client.get("/api/v3/auth/session").json()["spaces"]
    return next((item for item in items if item["workspace"] == workspace), None)


def private_world(storage, label: str, *, shared: bool = False):
    """owner 的工作区 + 一份设计；peer 是项目成员（真实团队，不是局外人）。"""

    scope = new_workspace(storage, OWNER, label)
    design_id = new_design(storage, scope)
    bind(storage, PEER, ResourceScope.project_scope(TENANT, PROJECT), Role.DEVELOPER)
    if shared:
        spaces_of(storage).set_workspace_visibility(scope, WorkspaceVisibility.SHARED)
    return scope, design_id


# ------------------------------------------------ 所有者一侧：发现与读取都不许回退


def test_owner_discovers_and_reads_own_private_workspace(storage) -> None:
    """收紧发现不能误伤所有者：自己的私有空间照旧可见、可读、可写。"""

    scope, design_id = private_world(storage, "o")
    with client_as(storage, OWNER) as owner:
        entry = listed(owner, scope.workspace)
        assert entry is not None, "所有者不得失去自己的工作区"
        assert entry["visibility"] == "private" and entry["owner"] == OWNER
        assert entry["role"] == Role.DEVELOPER.value
        assert session_listed(owner, scope.workspace) is not None
        assert owner.get(f"{root(scope)}/designs").status_code == 200
        draft = owner.get(design_root(scope, design_id) + "/draft")
        assert draft.status_code == 200, draft.text
        saved = owner.put(design_root(scope, design_id) + "/draft", json=draft.json()["draft"],
                          headers={"If-Match": draft.headers["ETag"]})
        assert saved.status_code == 200, saved.text


def test_owner_with_viewer_binding_still_lists_developer(storage) -> None:
    """同一 scope_key 多来源合并取最高角色：一条 viewer 绑定不得把所有者降级。"""

    scope = new_workspace(storage, PEER, "v")
    # 把已有的所有者绑定改成 viewer：数据库里确实只有 viewer 一行。
    bind(storage, PEER, scope, Role.VIEWER)
    with client_as(storage, PEER) as peer:
        entry = listed(peer, scope.workspace)
        assert entry is not None, "owned 查询必须独立于成员行发现工作区"
        assert entry["role"] == Role.DEVELOPER.value, "所有者在列表里的角色不得被弱绑定压低"


def test_tenant_and_project_bindings_still_appear_in_listing(storage) -> None:
    """租户/项目级授权不是工作区边界，没有可见性概念，必须照旧入账。"""

    bind(storage, STRANGER, ResourceScope.tenant_scope(TENANT), Role.TENANT_ADMIN)
    extra = "p" + uuid4().hex[:4]
    bind(storage, STRANGER, ResourceScope.project_scope(TENANT, extra), Role.PROJECT_ADMIN)
    with client_as(storage, STRANGER) as stranger:
        items = stranger.get("/api/v3/spaces").json()["items"]
        non_workspace = {(item["tenant"], item["project"], item["role"])
                         for item in items if item["workspace"] is None}
        assert (TENANT, None, Role.TENANT_ADMIN.value) in non_workspace, items
        assert (TENANT, extra, Role.PROJECT_ADMIN.value) in non_workspace, items
        # 这两条是 ProjectsPage 判断“能不能新建项目”的唯一依据，一条都不能少。
        assert sum(1 for item in items if item["workspace"] is None) == 2, items


# ---------------------------------------------- 直接绑定不再伪造私有工作区的发现权


def test_direct_binding_does_not_leak_private_space(storage) -> None:
    """本阶段核心：私有工作区对非所有者不可见，那么直接绑定也不该把它列进切换器。

    只补 SQL 过滤是不够的——``_spaces()`` 会拿 ``principal.bindings`` 再算一遍，
    那条绑定依然在库里。因此两个出口都要断言缺席。
    """

    scope, _ = private_world(storage, "d")
    bind(storage, PEER, scope, Role.DEVELOPER)
    with client_as(storage, PEER) as peer:
        assert listed(peer, scope.workspace) is None, "私有工作区经直接绑定泄漏到列表"
        assert session_listed(peer, scope.workspace) is None, "私有工作区经绑定补回会话"


def test_direct_binding_still_cannot_read_private_space(storage) -> None:
    """反向门：修复发现不一致靠的是收紧列表，不是放宽读取。"""

    scope, design_id = private_world(storage, "r")
    bind(storage, PEER, scope, Role.DEVELOPER)
    with client_as(storage, PEER) as peer:
        assert peer.get(f"{root(scope)}/designs").status_code == 404
        assert peer.get(design_root(scope, design_id) + "/draft").status_code == 404
        assert peer.get(f"{root(scope)}/overview").status_code == 404


def test_project_member_cannot_discover_private_space(storage) -> None:
    """项目成员身份不产生发现权：读不到就不该看得见。"""

    scope, _ = private_world(storage, "j")
    with client_as(storage, PEER) as peer:
        assert listed(peer, scope.workspace) is None
        assert peer.get(f"{root(scope)}/designs").status_code == 404


def test_tenant_admin_cannot_discover_private_space(storage) -> None:
    """管理员角色不自动获得他人私有空间的发现权（默认无 break-glass）。"""

    scope, _ = private_world(storage, "a")
    bind(storage, ADMIN, ResourceScope.tenant_scope(TENANT), Role.TENANT_ADMIN)
    with client_as(storage, ADMIN) as admin:
        assert listed(admin, scope.workspace) is None
        assert session_listed(admin, scope.workspace) is None
        assert admin.get(f"{root(scope)}/designs").status_code == 404
        # 项目管理员同样不是普遍读写权的通行证。
        bind(storage, ADMIN, ResourceScope.project_scope(TENANT, PROJECT), Role.PROJECT_ADMIN)
        assert admin.get(f"{root(scope)}/designs").status_code == 404


def test_break_glass_reads_private_space_without_discovering_it(storage) -> None:
    """break-glass 语义不变：可读、不可发现、可写仍然不行。"""

    scope, design_id = private_world(storage, "b")
    bind(storage, ADMIN, ResourceScope.tenant_scope(TENANT), Role.TENANT_ADMIN)
    with client_as(storage, ADMIN, break_glass=True) as admin:
        assert admin.get(f"{root(scope)}/designs").status_code == 200
        assert admin.get(design_root(scope, design_id) + "/draft").status_code == 200
        assert listed(admin, scope.workspace) is None, "特批是读取通道，不是发现通道"
        refused = admin.post(root(scope) + "/designs",
                             json={"design_key": "bgintrude", "top_module": "fifo"},
                             headers={"Accept": "application/json"})
        assert refused.status_code == 403, refused.text


# ----------------------------------------------------------- shared 一侧：发现与上限


def test_shared_project_member_lists_as_viewer_only(storage) -> None:
    """共享只开放阅读：项目 developer 在列表里必须是 viewer，不能冒充 workspace developer。"""

    scope, design_id = private_world(storage, "s", shared=True)
    with client_as(storage, PEER) as peer:
        entry = listed(peer, scope.workspace)
        assert entry is not None, "shared 工作区必须对项目成员可发现"
        assert entry["visibility"] == "shared" and entry["owner"] == OWNER
        assert entry["role"] == Role.VIEWER.value, "共享发现只给只读身份"
        assert session_listed(peer, scope.workspace) is not None
        assert peer.get(design_root(scope, design_id) + "/draft").status_code == 200


def test_shared_viewer_binding_is_not_upgraded_to_developer(storage) -> None:
    """直接绑到 viewer 就是 viewer：多来源合并不能顺手把人抬成可写身份。"""

    scope, design_id = private_world(storage, "sv", shared=True)
    bind(storage, PEER, scope, Role.VIEWER)
    with client_as(storage, PEER) as peer:
        entry = listed(peer, scope.workspace)
        assert entry is not None and entry["role"] == Role.VIEWER.value
        draft = peer.get(design_root(scope, design_id) + "/draft")
        assert draft.status_code == 200, draft.text
        refused = peer.put(design_root(scope, design_id) + "/draft", json=draft.json()["draft"],
                           headers={"If-Match": draft.headers["ETag"]})
        assert refused.status_code == 403, refused.text


def test_shared_developer_binding_is_not_downgraded(storage) -> None:
    """反向合并：shared 只读发现不得把已有的直接 developer 绑定压成 viewer。"""

    scope, _ = private_world(storage, "sd", shared=True)
    bind(storage, PEER, scope, Role.DEVELOPER)
    with client_as(storage, PEER) as peer:
        entry = listed(peer, scope.workspace)
        assert entry is not None and entry["role"] == Role.DEVELOPER.value
        assert entry["visibility"] == "shared"


def test_private_to_shared_restores_discovery(storage) -> None:
    """发现规则与读取同源，因此放开可见性时两侧都要立刻恢复。"""

    scope, design_id = private_world(storage, "ps")
    with client_as(storage, PEER) as peer:
        assert listed(peer, scope.workspace) is None
        spaces_of(storage).set_workspace_visibility(scope, WorkspaceVisibility.SHARED)
        entry = listed(peer, scope.workspace)
        assert entry is not None, "已共享的工作区对项目成员不可发现"
        assert entry["role"] == Role.VIEWER.value
        assert peer.get(design_root(scope, design_id) + "/draft").status_code == 200


# ------------------------------------------------------- 可见性切换的即时收敛（R2）


def test_shared_to_private_revokes_discovery_for_direct_member(storage) -> None:
    """Shared 转 Private 后，直接绑定成员不得仍从 session.spaces 发现该空间。"""

    scope, _ = private_world(storage, "sp", shared=True)
    bind(storage, PEER, scope, Role.DEVELOPER)
    with client_as(storage, PEER) as peer:
        assert listed(peer, scope.workspace) is not None, "前置条件：共享期确实可发现"
        spaces_of(storage).set_workspace_visibility(scope, WorkspaceVisibility.PRIVATE)
        assert listed(peer, scope.workspace) is None
        assert session_listed(peer, scope.workspace) is None


def test_shared_to_private_still_blocks_reads(storage) -> None:
    """切换后立即失效的是读取本身，列表收敛只是配套。"""

    scope, design_id = private_world(storage, "sr", shared=True)
    bind(storage, PEER, scope, Role.DEVELOPER)
    with client_as(storage, PEER) as peer:
        assert peer.get(design_root(scope, design_id) + "/draft").status_code == 200
        spaces_of(storage).set_workspace_visibility(scope, WorkspaceVisibility.PRIVATE)
        assert peer.get(design_root(scope, design_id) + "/draft").status_code == 404


def test_tightening_one_workspace_leaves_others_discoverable(storage) -> None:
    """收敛必须精确到 scope_key：不能因为一个转私有就把其余条目一起抹掉。"""

    keep, _ = private_world(storage, "k1", shared=True)
    tighten, _ = private_world(storage, "k2", shared=True)
    bind(storage, PEER, tighten, Role.DEVELOPER)
    with client_as(storage, PEER) as peer:
        assert listed(peer, keep.workspace) is not None
        assert listed(peer, tighten.workspace) is not None
        spaces_of(storage).set_workspace_visibility(tighten, WorkspaceVisibility.PRIVATE)
        assert listed(peer, keep.workspace) is not None, "无关的共享条目被连带抹除"
        assert listed(peer, tighten.workspace) is None
        assert peer.get(f"{root(keep)}/designs").status_code == 200


# --------------------------------------------------------- 孤儿绑定不再出现在列表


def test_orphan_workspace_membership_is_not_listed(storage) -> None:
    """R2：工作区行已不存在的成员绑定不再出现在空间列表里（本阶段接受的行为变化）。

    绑定行仍在库里（``platform_memberships`` 没有外键），但它指向的作用域连
    ``resolve_workspace`` 都会 404，摆出来只会成为一个点进去必然失败的入口。
    """

    ghost = ResourceScope.workspace_scope(TENANT, PROJECT, f"wdg{uuid4().hex[:8]}", PEER)
    bind(storage, PEER, ghost, Role.DEVELOPER)
    with storage.database.connection() as conn:
        row = storage.database.fetch_one(
            conn, "SELECT scope_key FROM platform_memberships WHERE subject=%s AND scope_key=%s",
            (PEER, ghost.scope_key),
        )
    assert row is not None, "前置条件：孤儿绑定确实写进了库（upsert_membership 不做存在性校验）"
    # 这个作用域连解析都做不到——摆进列表就是一条必然失败的入口。
    with pytest.raises(ResourceNotFoundError):
        spaces_of(storage).resolve_workspace(TENANT, PROJECT, ghost.workspace)
    with client_as(storage, PEER) as peer:
        assert listed(peer, ghost.workspace) is None, "孤儿工作区绑定仍出现在列表"
        assert session_listed(peer, ghost.workspace) is None
    # 绑定行本身不会被删除：只是既不进列表，也不进授权（``bindings_for`` 同样跳过无主的
    # 工作区行），两侧口径一致，不存在“看不见但改得动”的缝。
    with storage.database.connection() as conn:
        still = storage.database.fetch_one(
            conn, "SELECT role FROM platform_memberships WHERE subject=%s AND scope_key=%s",
            (PEER, ghost.scope_key),
        )
    assert still is not None and str(still["role"]) == Role.DEVELOPER.value


def test_listing_role_matches_real_read_capability(storage) -> None:
    """收尾总门：列表里每个工作区条目，其归属都说明它为什么可见、读得动。"""

    public, public_design = private_world(storage, "g1", shared=True)
    hidden, hidden_design = private_world(storage, "g2")
    bind(storage, PEER, hidden, Role.DEVELOPER)
    with client_as(storage, PEER) as peer:
        entries = {item["workspace"]: item for item in peer.get("/api/v3/spaces").json()["items"]
                   if item["workspace"]}
        for workspace in (public.workspace, hidden.workspace):
            entry = entries.get(workspace)
            scope = public if workspace == public.workspace else hidden
            design = public_design if workspace == public.workspace else hidden_design
            status = peer.get(design_root(scope, design) + "/draft").status_code
            if entry is None:
                assert status == 404, f"{workspace}: 列表无条目却读得动（{status}）"
            else:
                assert status == 200, f"{workspace}: 列表有条目但读不动（{status}）"
                assert entry["visibility"] == "shared", "读得动的非自有工作区必然已共享"
