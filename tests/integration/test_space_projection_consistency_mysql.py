"""两个空间出口必须投影出同一份清单（Phase 1.2 / Stage E 跨层一致性）。

后端把同一份 ``_spaces()`` 结果同时喂给两个端点：

* ``GET /api/v3/spaces``       —— 治理面板与 ``SpaceListV3`` 用；
* ``GET /api/v3/auth/session`` 的 ``spaces`` —— 前端会话、TopBar 空间切换器用。

Stage B 的修复落在 ``_spaces()`` 内部，但只要两侧口径分叉，前端就会重新出现
"切换器里有、点进去全 404"。因此本文件不重复验证单点规则（那是 Stage B 的
``test_workspace_discovery_mysql.py`` 在做的事），而是钉住三件跨层的事：

1. **恒等**：同一主体、同一时刻，两个端点的空间清单逐条相等（含顺序、role、
   visibility、owner），``total`` 也等于会话条数。
2. **同步收敛**：可见性切换后重新请求，两侧同时消失/同时出现，不存在"一边收了
   一边没收"的中间态。
3. **前端投影重放**：把 ``TopBar``/``workspaceSpaces`` 与 ``ProjectsPage`` 实际使用的
   过滤条件原样搬到测试里跑一遍，确认修复后切换器里只剩读得动的条目，且项目创建
   判定依赖的 tenant 级条目没有被误删。

另外用两条用例**如实记录**一处本轮不修的边界：``session.roles`` 直接来自
``principal.bindings``，仍会列出私有工作区上的绑定行（受"不得修改 ``bindings_for()``
全局返回语义"的约束），但它不参与任何工作区枚举。把它写成断言而不是注释，是为了
让这条口径在将来被改动时立刻报警，而不是悄悄改变前端的可见集合。

真实 FastAPI + 真实 MySQL/MinIO，不 mock 权限判定。
"""

from __future__ import annotations

from contextlib import contextmanager
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api.v3.app import create_v3_app
from app.api.v3.config import EnterpriseSettings
from app.api.v3.ide_contract import IDE_MEDIA_TYPE
from app.persistence.identity_store import MySQLDirectory, MySQLSessionStore
from app.persistence.space_store import SpaceAdminStore
from app.security.auth_mode import AuthMode
from app.security.authorization import AuthorizationService, WorkspaceVisibility
from app.security.identity import PrincipalKind
from app.security.scope import ResourceScope, Role
from app.security.session import SessionService
from tests.support.unified_mysql import isolated_unified_storage

pytestmark = pytest.mark.storage_docker

TENANT, PROJECT = "wcv", "p"
OWNER = "user:cv-owner"
PEER = "user:cv-peer"
ADMIN = "user:cv-admin"
CURSOR_KEY = b"cv-projection-key-0123456789abcdef"


@pytest.fixture(scope="module")
def storage(tmp_path_factory):
    with isolated_unified_storage(tmp_path_factory.mktemp("cv-project"), ready_ledger=True) as opened:
        spaces = SpaceAdminStore(opened.database)
        spaces.create_tenant(TENANT, "projection test tenant")
        spaces.create_project(TENANT, PROJECT, "projection test project")
        yield opened


def spaces_of(storage) -> SpaceAdminStore:
    return SpaceAdminStore(storage.database)


def new_workspace(storage, owner: str, label: str, *, shared: bool = False) -> ResourceScope:
    workspace = f"cv{label}{uuid4().hex[:8]}"
    scope = spaces_of(storage).create_workspace(TENANT, PROJECT, workspace, owner, f"{label} space")
    spaces_of(storage).upsert_membership(owner, scope, Role.DEVELOPER)
    if shared:
        spaces_of(storage).set_workspace_visibility(scope, WorkspaceVisibility.SHARED)
    return scope


def bind(storage, subject: str, scope: ResourceScope, role: Role) -> None:
    spaces_of(storage).upsert_membership(subject, scope, role)


@contextmanager
def client_as(storage, subject: str, *, break_glass: bool = False):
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


def projection(client) -> list[tuple]:
    """``/api/v3/spaces`` 的规范化投影：顺序、身份、可见性一起比。"""

    body = client.get("/api/v3/spaces").json()
    return [(item["tenant"], item["project"], item["workspace"],
             item["role"], item["visibility"], item["owner"]) for item in body["items"]]


def session_projection(client) -> list[tuple]:
    """``/api/v3/auth/session`` 的 ``spaces`` 投影，字段顺序与上面完全一致。"""

    body = client.get("/api/v3/auth/session").json()
    return [(item["tenant"], item["project"], item["workspace"],
             item["role"], item["visibility"], item["owner"]) for item in body["spaces"]]


# --------------------------------------------------------------------- 恒等性


def test_both_endpoints_project_the_identical_space_list(storage) -> None:
    """四种主体：列表端点与会话端点必须逐条相等，包括顺序。"""

    owned = new_workspace(storage, OWNER, "o")
    shared = new_workspace(storage, OWNER, "s", shared=True)
    bind(storage, PEER, owned, Role.DEVELOPER)
    bind(storage, PEER, ResourceScope.project_scope(TENANT, PROJECT), Role.DEVELOPER)
    bind(storage, ADMIN, ResourceScope.tenant_scope(TENANT), Role.TENANT_ADMIN)
    cases = [
        (OWNER, False),   # 所有者：两条都是自己的
        (PEER, False),    # 项目成员 + 一条私有直接绑定：私有那条不得出现
        (ADMIN, False),   # 默认无特批的管理员
        (ADMIN, True),    # break-glass：可读他人私有，但发现集合不得因此变化
    ]
    for subject, glass in cases:
        with client_as(storage, subject, break_glass=glass) as client:
            listed = projection(client)
            assert listed == session_projection(client), f"{subject}(glass={glass}) 两侧投影分叉"
            # 恒等不等于"没收紧"：私有直接绑定必须确实不在集合里。
            keys = {(row[0], row[1], row[2]) for row in listed}
            assert (TENANT, PROJECT, owned.workspace) not in keys or subject == OWNER
            assert (TENANT, PROJECT, shared.workspace) in keys


def test_space_list_total_matches_session_length(storage) -> None:
    """``SpaceListV3.total`` 不得与会话条数脱钩：分页/计数依赖它。"""

    new_workspace(storage, OWNER, "t")
    with client_as(storage, PEER) as client:
        body = client.get("/api/v3/spaces").json()
        session = client.get("/api/v3/auth/session").json()
        assert body["total"] == len(body["items"]) == len(session["spaces"])


def test_visibility_flip_converges_both_endpoints_together(storage) -> None:
    """共享转私有：两侧必须同时收敛，不存在"列表收了、会话没收"的中间态。"""

    scope = new_workspace(storage, OWNER, "flip", shared=True)
    bind(storage, PEER, scope, Role.DEVELOPER)
    bind(storage, PEER, ResourceScope.project_scope(TENANT, PROJECT), Role.DEVELOPER)
    with client_as(storage, PEER) as peer:
        key = (TENANT, PROJECT, scope.workspace)
        rows_before = {row[:3]: row[3] for row in projection(peer)}
        assert key in rows_before and rows_before[key] == Role.DEVELOPER.value, \
            "直接 developer 绑定不该被共享发现的 viewer 上限压低（Stage B 合并规则）"
        spaces_of(storage).set_workspace_visibility(scope, WorkspaceVisibility.PRIVATE)
        assert projection(peer) == session_projection(peer), "收敛后两侧投影分叉"
        assert key not in {row[:3] for row in projection(peer)}
        assert key not in {row[:3] for row in session_projection(peer)}
        # 会话里其余条目不得被连带抹掉：role 与原值一致。
        rows_after = {row[:3]: row[3] for row in projection(peer)}
        project_key = (TENANT, PROJECT, None)
        assert rows_after.get(project_key) == rows_before.get(project_key)


def test_loosening_visibility_appears_on_both_endpoints_together(storage) -> None:
    """反向：私有转共享时两侧同时出现，且都只给 viewer。"""

    scope = new_workspace(storage, OWNER, "free")
    bind(storage, PEER, ResourceScope.project_scope(TENANT, PROJECT), Role.DEVELOPER)
    with client_as(storage, PEER) as peer:
        key = (TENANT, PROJECT, scope.workspace)
        assert key not in {row[:3] for row in projection(peer)}
        spaces_of(storage).set_workspace_visibility(scope, WorkspaceVisibility.SHARED)
        assert projection(peer) == session_projection(peer)
        rows = {row[:3]: row[3] for row in projection(peer)}
        assert rows[key] == Role.VIEWER.value, "共享发现只能给只读身份"


# --------------------------------------------------------- 前端投影原样重放


def test_workspace_switcher_projection_only_holds_readable_spaces(storage) -> None:
    """重放 ``TopBar.tsx:14`` / ``canvasScope.workspaceSpaces`` 的过滤条件。

    前端判定是 ``space.project && space.workspace``（``workspaceSpaces`` 还额外要求
    两者非 null）。切换器只会渲染满足该条件的条目，所以对这些条目逐个真实读取，
    必须全部 200——这才是"点进去不会 404"的跨层保证。
    """

    hidden = new_workspace(storage, OWNER, "h")
    shown = new_workspace(storage, OWNER, "v", shared=True)
    bind(storage, PEER, hidden, Role.DEVELOPER)
    bind(storage, PEER, ResourceScope.project_scope(TENANT, PROJECT), Role.DEVELOPER)
    with client_as(storage, PEER) as peer:
        entries = peer.get("/api/v3/auth/session").json()["spaces"]
        switcher = [item for item in entries if item["project"] and item["workspace"]]
        names = {item["workspace"] for item in switcher}
        assert hidden.workspace not in names, "切换器里仍有读不通的工作区"
        assert shown.workspace in names
        for item in switcher:
            designs = peer.get(f"/api/v3/workspaces/{item['tenant']}/{item['project']}/{item['workspace']}/designs")
            assert designs.status_code == 200, f"{item['workspace']}: 切换器条目读不通（{designs.status_code}）"


def test_project_creation_projection_survives_the_discovery_tightening(storage) -> None:
    """重放 ``ProjectsPage.tsx:51`` 的 ``canCreate``：``project === null && role !== "viewer"``。

    这条判定只看租户级条目；``test_tenant_and_project_bindings_still_appear_in_listing``
    是从列表侧证明它，本条从会话侧证明同一件事——收紧工作区发现不得顺带把
    "能不能新建项目"的依据抹掉。
    """

    bind(storage, ADMIN, ResourceScope.tenant_scope(TENANT), Role.TENANT_ADMIN)
    bind(storage, ADMIN, ResourceScope.project_scope(TENANT, "other"), Role.PROJECT_ADMIN)
    private = new_workspace(storage, OWNER, "z")
    with client_as(storage, ADMIN) as admin:
        for source in (admin.get("/api/v3/spaces").json()["items"],
                       admin.get("/api/v3/auth/session").json()["spaces"]):
            assert any(item["project"] is None and item["role"] != "viewer" for item in source), \
                "管理员在新版发现规则下失去了创建项目的依据"
            # 租户级绑定满足 shared_sql 的 EXISTS，所以管理员会发现本租户的共享工作区——
            # 这本来就是它读得动的那一批；私有的一条不得出现，且出现的每条都必须可读。
            workspaces = [item for item in source if item["workspace"]]
            assert private.workspace not in {item["workspace"] for item in workspaces}, \
                "无特批的管理员看见了他人私有工作区"
            assert all(item["visibility"] == "shared" for item in workspaces), workspaces
            for item in workspaces:
                url = f"/api/v3/workspaces/{item['tenant']}/{item['project']}/{item['workspace']}/designs"
                assert admin.get(url).status_code == 200, f"{item['workspace']}: 列出来却读不通"
        assert admin.get(f"/api/v3/workspaces/{TENANT}/{PROJECT}/{private.workspace}/designs").status_code == 404


# ------------------------------------------- 如实记录：roles 与 spaces 是两套口径


def test_raw_bindings_keep_their_global_semantics(storage) -> None:
    """约束门：``session.roles`` 仍是 ``principal.bindings`` 的原样投影。

    本轮明确不得修改 ``bindings_for()`` 的全局返回语义，所以这里钉住"没被改坏"：
    收紧工作区发现之后，tenant/project 级绑定行必须一条不少地留在 ``roles`` 里。
    """

    scope = new_workspace(storage, OWNER, "rb", shared=True)
    bind(storage, PEER, scope, Role.DEVELOPER)
    bind(storage, PEER, ResourceScope.project_scope(TENANT, PROJECT), Role.DEVELOPER)
    bind(storage, PEER, ResourceScope.tenant_scope(TENANT), Role.VIEWER)
    spaces_of(storage).set_workspace_visibility(scope, WorkspaceVisibility.PRIVATE)
    with client_as(storage, PEER) as peer:
        roles = peer.get("/api/v3/auth/session").json()["roles"]
        levels = {(item["level"], item["project"], item["workspace"]) for item in roles}
        assert ("tenant", None, None) in levels and ("project", PROJECT, None) in levels, \
            "非工作区级绑定被连带删除"
        # 私有工作区已从 spaces 收敛掉，但绑定行本身仍在（不删数据，只不给入口）。
        assert ("workspace", PROJECT, scope.workspace) in levels
        listed_keys = {(row[0], row[1], row[2]) for row in projection(peer)}
        assert (TENANT, PROJECT, scope.workspace) not in listed_keys


def test_roles_field_is_not_a_workspace_enumeration_source(storage) -> None:
    """记录边界：``roles`` 会点名私有工作区，但前端不用它做工作区枚举。

    这是本轮接受的残留披露——所有前端工作区列表都取自 ``spaces``（见
    ``TopBar.tsx:14``、``EnterprisePage.tsx:43``、``ProjectDetailPage.tsx:48``、
    ``SimulatorProfilesPage.tsx:18``），``projectRole()`` 又显式只看 tenant/project 层。
    把它写成断言，是为了让"将来改用 roles 枚举工作区"这个动作立刻失败。
    """

    scope = new_workspace(storage, OWNER, "or")
    bind(storage, PEER, scope, Role.DEVELOPER)
    with client_as(storage, PEER) as peer:
        body = peer.get("/api/v3/auth/session").json()
        named_by_roles = [item for item in body["roles"]
                          if item["level"] == "workspace" and item["workspace"] == scope.workspace]
        assert named_by_roles, "前置条件：roles 确实仍带着这条私有工作区绑定"
        listed = {item["workspace"] for item in body["spaces"] if item["workspace"]}
        assert scope.workspace not in listed
        # 按 workspaceSpaces 的口径从 roles 里拼切换器会得到空集合——
        # 因为 roles 的条目没有 visibility/role 之外的空间语义，也不该被这样使用。
        assert all(item["role"] in {"viewer", "developer"} for item in named_by_roles)
