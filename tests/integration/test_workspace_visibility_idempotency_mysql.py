"""``set_workspace_visibility()`` 的幂等性与并发收敛（Phase 1.2 / Stage C）。

Stage A 实测确认：pymysql 未启用 ``CLIENT.FOUND_ROWS``，``cursor.rowcount`` 是
**changed rows**，同值 UPDATE 恒为 0，于是 ``if not changed: raise
ResourceNotFoundError`` 把"已经是目标值"误判成"工作区不存在"——第二次设置同一可见
性直接 404。

修复只放在持久层：同一事务内 ``SELECT ... FOR UPDATE`` 读现状 → 同值直接成功返回 →
异值才执行原 UPDATE。因此本文件的断言全部围绕四件事：

* 幂等：重复同值一律成功，且真的没有二次状态变更；
* 边界：不存在 / 归属不符 / 非工作区作用域仍然 404（没有把 0 行统统当成功）；
* 并发：同值与异值竞争都收敛到单一确定状态，不出现 404 假阴性、不出现死锁超时；
* 审计：每一次真实调用留一条判定记录，既不重复计，也不被"幂等成功"吞掉。

真实 FastAPI + 真实 ``AuthorizationService`` + 一次性 MySQL，不 mock 权限判定。
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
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

TENANT, PROJECT = "wiv", "p"
OWNER = "user:wiv-owner"
PEER = "user:wiv-peer"
CURSOR_KEY = b"wiv-idempotency-key-0123456789abcdef"


@pytest.fixture(scope="module")
def storage(tmp_path_factory):
    with isolated_unified_storage(tmp_path_factory.mktemp("wiv-idem"), ready_ledger=True) as opened:
        spaces = SpaceAdminStore(opened.database)
        spaces.create_tenant(TENANT, "idempotency test tenant")
        spaces.create_project(TENANT, PROJECT, "idempotency test project")
        yield opened


def spaces_of(storage) -> SpaceAdminStore:
    return SpaceAdminStore(storage.database)


def new_workspace(storage, owner: str, label: str,
                  visibility: WorkspaceVisibility = WorkspaceVisibility.PRIVATE) -> ResourceScope:
    workspace = f"wiv{label}{uuid4().hex[:7]}"
    scope = spaces_of(storage).create_workspace(
        TENANT, PROJECT, workspace, owner, f"{label} space", visibility
    )
    spaces_of(storage).upsert_membership(owner, scope, Role.DEVELOPER)
    return scope


def new_design(storage, scope: ResourceScope) -> str:
    design_id = uuid4().hex
    record = DesignStore(storage.database).create(_record(design_id, scope), draft=_body(design_id))
    adopt(DraftAssetService(storage.database, storage.artifacts), scope, record)
    return design_id


def world(storage, label: str,
          visibility: WorkspaceVisibility = WorkspaceVisibility.PRIVATE):
    """owner 的工作区 + 一份设计；peer 是项目成员（用于验证读取随可见性收敛）。"""

    scope = new_workspace(storage, OWNER, label, visibility)
    design_id = new_design(storage, scope)
    spaces_of(storage).upsert_membership(
        PEER, ResourceScope.project_scope(TENANT, PROJECT), Role.DEVELOPER
    )
    return scope, design_id


@contextmanager
def client_as(storage, subject: str):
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


def design_root(scope: ResourceScope, design_id: str) -> str:
    return (
        f"/api/v3/workspaces/{scope.tenant}/{scope.project}/{scope.workspace}"
        f"/designs/{design_id}"
    )


def visibility_body(scope: ResourceScope, value: WorkspaceVisibility) -> dict:
    return {"tenant": scope.tenant, "project": scope.project,
            "workspace": scope.workspace, "visibility": value.value}


def set_vis(client, scope: ResourceScope, value: WorkspaceVisibility):
    """走真实路由而不是直接调 store：用户症状出现在 HTTP 层。"""

    return client.post("/api/v3/workspaces/visibility", json=visibility_body(scope, value))


def visibility_of(storage, scope: ResourceScope) -> str | None:
    """结论只认库里的行，不接受接口回执作为证据。"""

    with storage.database.connection() as conn:
        row = storage.database.fetch_one(
            conn, "SELECT visibility FROM platform_workspaces "
                  "WHERE tenant_id=%s AND project_id=%s AND workspace_id=%s",
            (scope.tenant, scope.project, scope.workspace),
        )
    return None if row is None else str(row["visibility"])


def workspace_rows(storage, scope: ResourceScope) -> int:
    with storage.database.connection() as conn:
        row = storage.database.fetch_one(
            conn, "SELECT COUNT(*) AS total FROM platform_workspaces "
                  "WHERE tenant_id=%s AND project_id=%s AND workspace_id=%s",
            (scope.tenant, scope.project, scope.workspace),
        )
    return 0 if row is None else int(row["total"])


def audit_rows(storage, scope: ResourceScope) -> list[dict]:
    with storage.database.connection() as conn:
        return storage.database.fetch_all(
            conn, "SELECT audit_id, subject, outcome, reason FROM platform_audit"
                  " WHERE action='publish_workspace' AND scope_key=%s ORDER BY audit_id",
            (scope.scope_key,),
        )


# ------------------------------------------------ 幂等：重复同值一律成功且零副作用


def test_repeated_same_value_update_succeeds_at_store_level(storage) -> None:
    """持久层本身必须幂等：第二次设同值不再抛 404。"""

    scope = new_workspace(storage, OWNER, "s1", WorkspaceVisibility.SHARED)
    assert visibility_of(storage, scope) == "shared"
    for _ in range(3):
        spaces_of(storage).set_workspace_visibility(scope, WorkspaceVisibility.SHARED)
    assert visibility_of(storage, scope) == "shared"
    # private 一侧同样：首轮就是默认值，重复设置即刻命中"同值"分支。
    private = new_workspace(storage, OWNER, "s2")
    for _ in range(3):
        spaces_of(storage).set_workspace_visibility(private, WorkspaceVisibility.PRIVATE)
    assert visibility_of(storage, private) == "private"


def test_repeated_api_visibility_calls_return_200(storage) -> None:
    """用户可见症状：切换器里的"发布/撤回"重复点一次不该变成 RESOURCE_NOT_FOUND。"""

    scope, _ = world(storage, "a1", WorkspaceVisibility.SHARED)
    with client_as(storage, OWNER) as owner:
        codes = [set_vis(owner, scope, WorkspaceVisibility.SHARED).status_code for _ in range(3)]
        assert codes == [200, 200, 200], codes
        assert visibility_of(storage, scope) == "shared"
        # 转私有后同样可重复：幂等与方向无关。
        down = [set_vis(owner, scope, WorkspaceVisibility.PRIVATE).status_code for _ in range(2)]
        assert down == [200, 200], down
    assert visibility_of(storage, scope) == "private"


def test_same_value_update_leaves_no_other_state_behind(storage) -> None:
    """幂等成功必须是"什么都没再改"：不换归属、不多出行、不动成员、不动内容。"""

    scope, design_id = world(storage, "a2", WorkspaceVisibility.SHARED)
    with client_as(storage, OWNER) as owner:
        before = owner.get(design_root(scope, design_id) + "/draft")
        assert before.status_code == 200, before.text
        members_before = spaces_of(storage).list_members(scope)
        created_before = None
        with storage.database.connection() as conn:
            row = storage.database.fetch_one(
                conn, "SELECT created_at FROM platform_workspaces "
                      "WHERE tenant_id=%s AND project_id=%s AND workspace_id=%s",
                (scope.tenant, scope.project, scope.workspace),
            )
            created_before = row["created_at"]
        for _ in range(4):
            assert set_vis(owner, scope, WorkspaceVisibility.SHARED).status_code == 200
        after = owner.get(design_root(scope, design_id) + "/draft")
        assert after.status_code == 200, after.text
        # 草稿 ETag 不动：证明重复调用没有碰任何内容 artifact。
        assert after.headers["ETag"] == before.headers["ETag"]
    assert spaces_of(storage).list_members(scope) == members_before
    assert workspace_rows(storage, scope) == 1, "重复设置可见性不得复制工作区行"
    with storage.database.connection() as conn:
        row = storage.database.fetch_one(
            conn, "SELECT created_at, owner_subject FROM platform_workspaces "
                  "WHERE tenant_id=%s AND project_id=%s AND workspace_id=%s",
            (scope.tenant, scope.project, scope.workspace),
        )
    assert row is not None
    assert row["created_at"] == created_before, "幂等调用不得刷新创建时间"
    assert str(row["owner_subject"]) == OWNER, "幂等调用不得改变归属"


# ------------------------------------------------------- 边界：0 行不等于统统成功


def test_unknown_workspace_still_raises_not_found(storage) -> None:
    ghost = ResourceScope.workspace_scope(TENANT, PROJECT, f"wivg{uuid4().hex[:7]}", OWNER)
    with pytest.raises(ResourceNotFoundError):
        spaces_of(storage).set_workspace_visibility(ghost, WorkspaceVisibility.SHARED)
    with pytest.raises(ResourceNotFoundError):
        spaces_of(storage).set_workspace_visibility(ghost, WorkspaceVisibility.PRIVATE)


def test_wrong_owner_scope_still_raises_not_found(storage) -> None:
    """``owner_subject`` 条件保留：归属不符时既不改他人行，也不报成功。"""

    scope, _ = world(storage, "o1", WorkspaceVisibility.SHARED)
    spoofed = ResourceScope.workspace_scope(TENANT, PROJECT, scope.workspace, PEER)
    with pytest.raises(ResourceNotFoundError):
        spaces_of(storage).set_workspace_visibility(spoofed, WorkspaceVisibility.SHARED)
    # 同值 + 错误归属同样不能走"直接返回"的捷径。
    with pytest.raises(ResourceNotFoundError):
        spaces_of(storage).set_workspace_visibility(spoofed, WorkspaceVisibility.PRIVATE)
    assert visibility_of(storage, scope) == "shared"


def test_non_workspace_scope_is_rejected(storage) -> None:
    project = ResourceScope.project_scope(TENANT, PROJECT)
    with pytest.raises(ResourceNotFoundError):
        spaces_of(storage).set_workspace_visibility(project, WorkspaceVisibility.SHARED)


def test_missing_workspace_visibility_call_is_404_via_api(storage) -> None:
    """路由侧的 404 语义不变：真的不存在的工作区仍然是 RESOURCE_NOT_FOUND。"""

    ghost = f"wivx{uuid4().hex[:7]}"
    with client_as(storage, OWNER) as owner:
        missing = owner.post(
            "/api/v3/workspaces/visibility",
            json={"tenant": TENANT, "project": PROJECT, "workspace": ghost,
                  "visibility": "shared"},
        )
        assert missing.status_code == 404, missing.text
        assert missing.json()["code"] == "RESOURCE_NOT_FOUND"


def test_non_owner_visibility_stays_403(storage) -> None:
    """幂等改造不得松动所有权：非所有者反复尝试仍是 403，不是 404 也不是 200。"""

    scope, _ = world(storage, "n1", WorkspaceVisibility.SHARED)
    with client_as(storage, PEER) as peer:
        for value in (WorkspaceVisibility.PRIVATE, WorkspaceVisibility.SHARED):
            refused = set_vis(peer, scope, value)
            assert refused.status_code == 403, refused.text
            assert refused.json()["code"] == "ACCESS_DENIED"
    assert visibility_of(storage, scope) == "shared"


# --------------------------------------------------------------------- 并发


def test_concurrent_same_value_updates_all_succeed(storage) -> None:
    """八个并发同值写：全部成功，最终值确定，没有出现锁等待导致的假 404。"""

    scope = new_workspace(storage, OWNER, "c1", WorkspaceVisibility.SHARED)
    failures: list[object] = []

    def worker() -> None:
        try:
            spaces_of(storage).set_workspace_visibility(scope, WorkspaceVisibility.SHARED)
        except Exception as exc:  # noqa: BLE001 - 收集线程内异常供主线程判定
            failures.append(exc)

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda _: worker(), range(8)))
    assert not failures, [repr(item) for item in failures]
    assert visibility_of(storage, scope) == "shared"
    assert workspace_rows(storage, scope) == 1


def test_concurrent_opposing_updates_converge(storage) -> None:
    """异值竞争：两个方向都只能得到成功，状态收敛到其中之一，且读侧立即一致。"""

    scope, design_id = world(storage, "c2", WorkspaceVisibility.PRIVATE)
    order = [WorkspaceVisibility.SHARED if i % 2 else WorkspaceVisibility.PRIVATE for i in range(8)]
    failures: list[object] = []

    def worker(value: WorkspaceVisibility) -> None:
        try:
            spaces_of(storage).set_workspace_visibility(scope, value)
        except Exception as exc:  # noqa: BLE001
            failures.append(exc)

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(worker, order))
    assert not failures, [repr(item) for item in failures]
    final = visibility_of(storage, scope)
    assert final in {WorkspaceVisibility.SHARED.value, WorkspaceVisibility.PRIVATE.value}
    # 并发结束后，"能不能读"必须与最终可见性严格一致：锁没让状态与授权脱钩。
    with client_as(storage, PEER) as peer:
        status = peer.get(design_root(scope, design_id) + "/draft").status_code
        assert status == (200 if final == "shared" else 404), f"visibility={final}, read={status}"
        entry = next((item for item in peer.get("/api/v3/spaces").json()["items"]
                      if item["workspace"] == scope.workspace), None)
        assert (entry is not None) == (final == "shared")


def test_concurrent_first_real_change_is_not_lost(storage) -> None:
    """并发里若混入一次真正的状态迁移，它必须落地而不是被同值分支吞掉。"""

    scope = new_workspace(storage, OWNER, "c3", WorkspaceVisibility.PRIVATE)
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(spaces_of(storage).set_workspace_visibility, scope,
                               WorkspaceVisibility.SHARED) for _ in range(4)]
        for future in futures:
            future.result()
    assert visibility_of(storage, scope) == "shared"


# ----------------------------------------------------------------- 审计


def test_audit_records_exactly_one_decision_per_call(storage) -> None:
    """幂等成功仍然是一次真实授权：每次调用一条 allowed，不多不少、不被吞掉。"""

    scope, _ = world(storage, "u1", WorkspaceVisibility.SHARED)
    baseline = len(audit_rows(storage, scope))
    with client_as(storage, OWNER) as owner:
        for _ in range(3):
            assert set_vis(owner, scope, WorkspaceVisibility.SHARED).status_code == 200
        # 随后一次转私有是真实变更，审计口径不变。
        assert set_vis(owner, scope, WorkspaceVisibility.PRIVATE).status_code == 200
    rows = audit_rows(storage, scope)
    assert len(rows) - baseline == 4, [(str(r["outcome"]), str(r["reason"])) for r in rows]
    assert [str(row["outcome"]) for row in rows[baseline:]] == ["allowed"] * 4
    assert {str(row["subject"]) for row in rows[baseline:]} == {OWNER}
    assert visibility_of(storage, scope) == "private"
