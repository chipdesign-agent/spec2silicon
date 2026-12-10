"""P3 真存储集成：双画布互不覆盖、已发布版本改不动、重登后配置全在。

单元层用 Mock 盯控制器「不该越过什么」；这一层盯「越过以后 MySQL 里究竟留下了什么」：

* RTL 结构画布与验证画布各自持有 head 行与历史行，写一边绝不能动另一边；
* 已发布版本的图正文与 DAG 一旦落库就是死行，后续草稿写入只能新增版本；
* 一个 Design 下多个 Task/Revision/Plan 各归各的 head，指针不能互相顶掉；
* 换一个会话（等价于刷新/重登）必须把全部配置原样读回来，CAS 标签继续能用。

unified_14/15 的逐步故障恢复在 ``tests/integration/test_asset_migrations_mysql.py``
里盯；这里只补一条「真实业务写入之后重入迁移仍然幂等」的核验，确认新增表在
有数据时不会被重建，也不会被 ``verify_migrations`` 判成形状漂移。
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from copy import deepcopy
from uuid import uuid4

import pytest

from app.persistence.schema import applied_migrations, table_names
from app.persistence.space_store import SpaceAdminStore
from app.scheduling.unified_publication import SIMULATION_PROFILE
from app.verification.workflow_models import WorkflowGraph
from tests.integration.test_draft_assets_mysql import adopt
from tests.integration.test_ide_design_api_mysql import (
    checked,
    client_for,
    commit_http,
    create,
)
from tests.support.unified_mysql import UnifiedMySQLFixture, isolated_unified_storage

pytestmark = pytest.mark.storage_docker

RESOURCES = {"cpus": 2, "memory_mib": 2048, "timeout_s": 600}
#: 批准目录里真实存在的开源配方；不在目录里的名字一律 4xx，前端传不进来。
PROFILE_SPEC = {
    "schema": 1, "catalogue_profile_id": "verilator", "hdl_standard": "systemverilog-2017",
    "trace_format": "vcd", "coverage": True, "stages": ["lint", "simulation"],
    "resources": dict(RESOURCES),
}
P3_TABLES = (
    "platform_verification_task_bindings",
    "platform_verification_workflow_drafts",
    "platform_verification_workflow_draft_versions",
    "platform_verification_workflow_versions",
    "platform_verification_plan_bindings",
    "platform_simulator_profiles",
    "platform_simulator_profile_versions",
)


@pytest.fixture(scope="module")
def storage(tmp_path_factory: pytest.TempPathFactory) -> Iterator[UnifiedMySQLFixture]:
    root = tmp_path_factory.mktemp("p3-canvases")
    # 一条 P3 链路横跨设计草稿、Task/Plan、工作流、Profile 五拨路由，逐用例重启
    # mysql+minio 只会把「等容器就绪」变成随机基础设施故障。
    with isolated_unified_storage(root, ready_ledger=True) as opened:
        spaces = SpaceAdminStore(opened.database)
        spaces.create_tenant("assets", "P3 双画布集成测试租户")
        spaces.create_project("assets", "p", "P3 双画布集成测试项目")
        yield opened


# --------------------------------------------------------------------- 夹具

def ws(scope) -> str:
    return f"/api/v3/workspaces/{scope.tenant}/{scope.project}/{scope.workspace}"


def design_root(scope, design_id: str) -> str:
    return f"{ws(scope)}/designs/{design_id}"


def task_root(scope, task_id: str) -> str:
    return f"{ws(scope)}/tasks/{task_id}"


def plain(response, status=200):
    """v3 通用路由（Task/Plan）没有 IDE 头，只校验状态码与 JSON。"""

    assert response.status_code == status, response.text
    return response.json()


def node(kind, *, x=0, y=0, config=None):
    body = {"id": kind, "kind": kind, "position": {"x": x, "y": y}}
    if config:
        body["config"] = config
    return body


def graph(nodes, *, edges=(), control=()):
    return {"schema": 1, "nodes": [dict(item) for item in nodes],
            "data_edges": [dict(item) for item in edges], "control_edges": [dict(item) for item in control]}


def sim_plus_formal(*, seed=7):
    """最小可发布图：仿真 + 形式，形式必需输入由仿真结果驱动。"""

    return graph(
        [node("simulation", config={"seed": seed}), node("formal", x=280)],
        edges=[{"source": "simulation", "from": "results", "target": "formal", "to": "sim"}],
        control=[{"source": "simulation", "target": "formal", "trigger": "on_success"}],
    )


def lint_plus_sim(*, x=120):
    return graph([node("lint"), node("simulation", x=x)])


def as_document(payload):
    """把 HTTP 回显的图与本地正文都归一到服务端语义文档再比，避免键序假阴性。"""

    return WorkflowGraph.model_validate(payload).document()


def new_task(client, scope, design_id, key):
    created = plain(client.post(f"{design_root(scope, design_id)}/tasks", json={
        "task_key": key, "name": f"P3 {key}", "description": "双画布集成夹具",
        "initial_plan": {"profile": SIMULATION_PROFILE, "profile_version": 1,
                         "resources": dict(RESOURCES), "top_module": "fifo", "accept_clamp": False},
        "initial_message": "初始计划",
    }, headers={"Accept": "application/json"}), 201)
    return created["task"]["task_id"], created["initial_plan"]["plan_version_id"]


def draft_pair(client, scope, task_id):
    return get_ide(client, f"{task_root(scope, task_id)}/workflow/draft")


def get_ide(client, url):
    """IDE 路由统一「正文 + 标签」一起取：写路径必须用刚读到的标签。"""

    response = client.get(url)
    return checked(response), response.headers["ETag"]


def save_draft(client, scope, task_id, payload, tag, *, message="集成写入"):
    return checked(client.put(f"{task_root(scope, task_id)}/workflow/draft",
                             json={"schema": 1, "graph": payload, "message": message},
                             headers={"If-Match": tag}))


def publish(client, scope, task_id, tag, *, message="发布"):
    return checked(client.post(f"{task_root(scope, task_id)}/workflow/versions",
                              json={"schema": 1, "message": message}, headers={"If-Match": tag}), 201)


def create_profile(client, scope, key, spec=None):
    return checked(client.post(f"{ws(scope)}/simulator-profiles", json={
        "schema": 1, "name": f"sim-{key}", "display_name": f"Sim {key}",
        "description": "P3 集成配方", "spec": spec or PROFILE_SPEC, "message": "初始版本",
    }, headers={"Idempotency-Key": f"profile-{key}"}), 201)


def head_rows(storage, scope, design_id, task_id=None):
    """三条 head 行：来源、结构、验证各自独立，任何一次写都只能动自己那一行。"""

    with storage.database.connection() as conn:
        source = storage.database.fetch_one(
            conn, "SELECT version,checksum FROM platform_design_draft_heads "
                  "WHERE scope_key=%s AND design_id=%s", (scope.scope_key, design_id))
        structure = storage.database.fetch_one(
            conn, "SELECT version,checksum FROM platform_structure_drafts "
                  "WHERE scope_key=%s AND design_id=%s", (scope.scope_key, design_id))
        workflow = None if task_id is None else storage.database.fetch_one(
            conn, "SELECT version,checksum FROM platform_verification_workflow_drafts "
                  "WHERE scope_key=%s AND task_id=%s", (scope.scope_key, task_id))
    return source, structure, workflow


def row_count(storage, table, **where):
    clause = " AND ".join(f"{key}=%s" for key in where) or "1=1"
    with storage.database.connection() as conn:
        row = storage.database.fetch_one(conn, f"SELECT COUNT(*) AS n FROM {table} WHERE {clause}",
                                         tuple(where.values()))
    return int(row["n"])


def version_row(storage, workflow_version_id):
    """已发布版本的原始行：正文与两份摘要直接来自存储，不经任何投影。"""

    with storage.database.connection() as conn:
        return storage.database.fetch_one(
            conn, "SELECT version,graph_json,dag_json,checksum,dag_checksum,compiler_version,message "
                  "FROM platform_verification_workflow_versions WHERE workflow_version_id=%s",
            (workflow_version_id,))


# ----------------------------------------------------------------- 用例集合

def test_p3_tables_survive_a_second_migration_pass(storage) -> None:
    scope, design, _, service = create(storage)
    adopt(service, scope, design)
    with client_for(storage, scope, full_app=True) as (client, _, _):
        task_id, _plan = new_task(client, scope, design.design_id, "reentry")
        tag = client.get(f"{task_root(scope, task_id)}/workflow/draft").headers["ETag"]
        saved = save_draft(client, scope, task_id, lint_plus_sim(), tag)
        assert saved["version"] == 1
        create_profile(client, scope, "reentry")

    with storage.database.connection(autocommit=True) as conn:
        before = applied_migrations(conn)
        assert {"unified_14_task_workflow", "unified_15_profiles_providers"} <= set(before)
    # 已经有数据的尾段必须整段跳过：重入一条 DDL 都不执行。
    assert storage.database.apply_unified_schema() == ()
    with storage.database.connection(autocommit=True) as conn:
        assert applied_migrations(conn) == before
        names = table_names(conn)
    for table in P3_TABLES:
        assert table in names, table


def test_structure_canvas_and_verification_canvas_never_overwrite_each_other(storage) -> None:
    scope, design, _, service = create(storage)
    adopt(service, scope, design)
    url = design_root(scope, design.design_id)
    with client_for(storage, scope, full_app=True) as (client, _, _):
        task_id, _plan = new_task(client, scope, design.design_id, "canvas-a")
        structure, structure_tag = get_ide(client, url + "/structure/draft")
        source, source_tag = get_ide(client, url + "/draft")
        _wf, wf_tag = draft_pair(client, scope, task_id)

        # 1) 只动结构画布：验证画布的 head 与历史行都必须原地不动。
        moved = deepcopy(structure["draft"])
        moved["blocks"]["b1"]["x"] += 24
        saved_structure = checked(client.put(url + "/structure/draft", json=moved,
                                            headers={"If-Match": structure_tag}))
        assert saved_structure["structure_version"] == structure["structure_version"] + 1
        assert row_count(storage, "platform_verification_workflow_drafts", task_id=task_id) == 0
        assert row_count(storage, "platform_verification_workflow_draft_versions", task_id=task_id) == 0
        assert draft_pair(client, scope, task_id)[0]["version"] == 0

        # 2) 只动来源画布，再写验证草稿：另外两条 head 都不能被顺手改掉。
        before = head_rows(storage, scope, design.design_id, task_id)
        assert before[2] is None, "验证画布此时还不该有 head 行"
        reparam = deepcopy(source["draft"])
        reparam["parameters"]["DEPTH"] = 32
        after = checked(client.put(url + "/draft", json=reparam, headers={"If-Match": source_tag}))
        assert after["source_version"] == source["source_version"] + 1
        stable = head_rows(storage, scope, design.design_id, task_id)
        assert stable[1] == before[1], "来源写入改动了结构画布 head"
        draft = save_draft(client, scope, task_id, lint_plus_sim(), wf_tag)
        assert draft["version"] == 1
        assert head_rows(storage, scope, design.design_id, task_id)[:2] == stable[:2], \
            "验证画布写入改动了设计侧两条 head"
        assert get_ide(client, url + "/structure/draft")[0]["structure_version"] == \
            saved_structure["structure_version"]

        # 3) 发布与提交 Revision 互不相干：提交只推进设计侧，发布只推进验证侧。
        published = publish(client, scope, task_id, draft_pair(client, scope, task_id)[1])
        version_id = published["version"]["workflow_version_id"]
        frozen = version_row(storage, version_id)
        design_heads = head_rows(storage, scope, design.design_id, task_id)[:2]
        revisions_before = row_count(storage, "platform_unified_revisions", design_id=design.design_id)
        revision = commit_http(client, url, "p3-canvas-commit")
        assert len(revision) == 32
        assert row_count(storage, "platform_unified_revisions", design_id=design.design_id) == revisions_before + 1
        assert head_rows(storage, scope, design.design_id, task_id)[:2] == design_heads, \
            "提交 Revision 改写了设计侧 head"
        assert version_row(storage, version_id) == frozen, "提交 Revision 改写了已发布版本"

        # 4) 反向：再改结构画布不能改动已发布版本的原始行，也不能追加版本行。
        again, again_tag = get_ide(client, url + "/structure/draft")
        second = deepcopy(again["draft"])
        second["blocks"]["b1"]["y"] += 40
        bumped = checked(client.put(url + "/structure/draft", json=second, headers={"If-Match": again_tag}))
        assert bumped["structure_version"] == again["structure_version"] + 1
        assert version_row(storage, version_id) == frozen, "结构画布写入改写了已发布版本"
        assert row_count(storage, "platform_verification_workflow_versions", task_id=task_id) == 1


def test_tasks_under_one_design_keep_independent_workflow_state(storage) -> None:
    scope, design, _, service = create(storage)
    adopt(service, scope, design)
    url = design_root(scope, design.design_id)
    with client_for(storage, scope, full_app=True) as (client, _, _):
        first_revision = commit_http(client, url, "multi-rev-1")
        task_a, plan_a = new_task(client, scope, design.design_id, "task-a")
        task_b, plan_b = new_task(client, scope, design.design_id, "task-b")
        assert task_a != task_b and plan_a != plan_b
        assert len(first_revision) == 32

        tag_a = draft_pair(client, scope, task_a)[1]
        # 同一 Design 下两个 Task 的草稿 head 各自独立，写 A 不会给 B 造出行。
        save_draft(client, scope, task_a, lint_plus_sim(), tag_a)
        assert draft_pair(client, scope, task_b)[0]["version"] == 0
        assert row_count(storage, "platform_verification_workflow_drafts", task_id=task_b) == 0

        published = publish(client, scope, task_a, draft_pair(client, scope, task_a)[1])
        version_id = published["version"]["workflow_version_id"]
        # Task B 的绑定只能引用自己的版本：跨 Task 顶指针要说「不存在」。
        binding_b_url = f"{task_root(scope, task_b)}/binding"
        cross = client.put(binding_b_url,
                           json={"schema": 1, "revision_id": first_revision,
                                 "workflow_version_id": version_id},
                           headers={"If-Match": get_ide(client, binding_b_url)[1]})
        assert cross.status_code == 404, cross.text

        structure, structure_tag = get_ide(client, url + "/structure/draft")
        body = deepcopy(structure["draft"])
        body["blocks"]["b1"]["x"] += 15
        checked(client.put(url + "/structure/draft", json=body, headers={"If-Match": structure_tag}))
        second_revision = commit_http(client, url, "multi-rev-2")
        assert second_revision != first_revision

        # 两个 Task 各自绑不同的 Revision，互不覆盖。
        binding_a_url = f"{task_root(scope, task_a)}/binding"
        binding_a = checked(client.put(binding_a_url, json={"schema": 1, "revision_id": first_revision},
                                       headers={"If-Match": get_ide(client, binding_a_url)[1]}))
        binding_b = checked(client.put(binding_b_url, json={"schema": 1, "revision_id": second_revision},
                                       headers={"If-Match": get_ide(client, binding_b_url)[1]}))
        assert (binding_a["revision_id"], binding_b["revision_id"]) == (first_revision, second_revision)
        assert binding_a["task_id"] == task_a and binding_b["binding_version"] == 1
        assert row_count(storage, "platform_verification_task_bindings", task_id=task_a) == 1

        # Task A 追加第二个 Plan 版本，不动 Task B 的最新计划指针。
        appended = plain(client.post(f"{task_root(scope, task_a)}/plan-versions", json={
            "profile": SIMULATION_PROFILE, "profile_version": 1,
            "resources": {**RESOURCES, "memory_mib": 4096}, "top_module": "fifo",
            "accept_clamp": False, "message": "加大内存",
        }, headers={"Accept": "application/json"}), 201)
        assert appended["plan"]["version"] == 2
        task_after = plain(client.get(f"{url}/tasks/{task_a}", headers={"Accept": "application/json"}))
        assert task_after["latest_plan_version"] == 2
        other_task = plain(client.get(f"{url}/tasks/{task_b}", headers={"Accept": "application/json"}))
        assert other_task["latest_plan_version"] == 1


def test_published_versions_are_immune_to_later_draft_writes(storage) -> None:
    scope, design, _, service = create(storage)
    adopt(service, scope, design)
    url = design_root(scope, design.design_id)
    with client_for(storage, scope, full_app=True) as (client, _, _):
        task_id, _plan = new_task(client, scope, design.design_id, "publish-immutable")
        revision = commit_http(client, url, "p3-publish-rev")
        assert len(revision) == 32
        tag = draft_pair(client, scope, task_id)[1]
        draft = save_draft(client, scope, task_id, lint_plus_sim(), tag)
        assert draft["validation"]["valid"] is True

        first = publish(client, scope, task_id, draft_pair(client, scope, task_id)[1], message="v1")
        version_id = first["version"]["workflow_version_id"]
        frozen = version_row(storage, version_id)
        assert frozen["version"] == 1 and frozen["message"] == "v1"
        assert as_document(json.loads(frozen["graph_json"])) == as_document(lint_plus_sim())

        # 同一 head 重放发布：语义相同 → 200 且不新增版本行。
        replay = checked(client.post(f"{task_root(scope, task_id)}/workflow/versions",
                                    json={"schema": 1, "message": "v1"},
                                    headers={"If-Match": draft_pair(client, scope, task_id)[1]}))
        assert replay["created"] is False
        assert replay["version"]["workflow_version_id"] == version_id
        assert row_count(storage, "platform_verification_workflow_versions", task_id=task_id) == 1

        # 草稿继续演进并发布 v2：v1 的原始行必须一个字节都没变。
        evolved = sim_plus_formal()
        tag2 = draft_pair(client, scope, task_id)[1]
        save_draft(client, scope, task_id, evolved, tag2)
        second = publish(client, scope, task_id, draft_pair(client, scope, task_id)[1], message="v2")
        assert second["created"] is True and second["version"]["version"] == 2
        assert second["version"]["workflow_version_id"] != version_id
        assert version_row(storage, version_id) == frozen, "已发布版本被后续草稿写入改写了"

        # 再保存一版草稿（不发布）：head 变了，历史版本行仍然原样。
        save_draft(client, scope, task_id, graph([node("simulation", config={"seed": 99})]),
                   draft_pair(client, scope, task_id)[1], message="只是草稿")
        assert version_row(storage, version_id) == frozen
        assert version_row(storage, second["version"]["workflow_version_id"])["version"] == 2
        assert row_count(storage, "platform_verification_workflow_versions", task_id=task_id) == 2
        assert row_count(storage, "platform_verification_workflow_draft_versions", task_id=task_id) == 3

        # 列表按版本倒序，详情能逐版本回放；草稿 head 与已发布摘要不是一回事。
        page = checked(client.get(f"{task_root(scope, task_id)}/workflow/versions?limit=1"))
        assert page["has_more"] is True and len(page["items"]) == 1
        assert page["items"][0]["version"] == 2 and "graph" not in page["items"][0]
        detail = checked(client.get(f"{task_root(scope, task_id)}/workflow/versions/{version_id}"))
        assert as_document(detail["graph"]) == as_document(lint_plus_sim())
        assert detail["dag_checksum"] == frozen["dag_checksum"]

        # 过期的 CAS 标签一律 412，客户端不能拿旧 head 覆盖新状态。
        stale = '"ide-v1-' + "0" * 64 + '"'
        assert client.put(f"{task_root(scope, task_id)}/workflow/draft",
                          json={"schema": 1, "graph": lint_plus_sim()},
                          headers={"If-Match": stale}).status_code == 412
        assert client.post(f"{task_root(scope, task_id)}/workflow/versions", json={"schema": 1},
                           headers={"If-Match": stale}).status_code == 412


def test_plan_full_input_pin_is_append_only_per_plan_version(storage) -> None:
    scope, design, _, service = create(storage)
    adopt(service, scope, design)
    url = design_root(scope, design.design_id)
    with client_for(storage, scope, full_app=True) as (client, _, _):
        task_id, plan_id = new_task(client, scope, design.design_id, "pin-immutable")
        revision = commit_http(client, url, "p3-pin-rev")
        profile = create_profile(client, scope, "pin")
        profile_version_id = profile["version"]["profile_version_id"]
        draft = save_draft(client, scope, task_id, sim_plus_formal(),
                           draft_pair(client, scope, task_id)[1])
        workflow_version_id = publish(client, scope, task_id,
                                      draft_pair(client, scope, task_id)[1])["version"]["workflow_version_id"]
        assert draft["version"] == 1

        pin = {
            "schema": 2, "pin": {
                "revision_id": revision, "workflow_version_id": workflow_version_id,
                "simulator_profile_version_id": profile_version_id, "top_module": "fifo",
                "resources": dict(RESOURCES), "seed": 7, "repeats": 2,
                "providers": [{"stage": "simulation", "backend": "local"},
                              {"stage": "lint", "backend": "local"}],
                "assets": {"files": [{"path": "tb/test_fifo.py", "role": "testbench",
                                      "checksum": "sha256:" + "1" * 64, "size_bytes": 1200}],
                           "expected_tests": 7},
            },
        }
        full_input = f"{task_root(scope, task_id)}/plan-versions/{plan_id}/full-input"
        pinned = checked(client.put(full_input, json=pin, headers={"Idempotency-Key": "pin-1"}), 201)
        assert pinned["created"] is True
        assert pinned["binding"]["pin"]["seed"] == 7
        binding_id = pinned["binding"]["plan_binding_id"]

        # 同内容重放（换一个幂等键也一样）：只读回原登记，绝不写第二行。
        replay = checked(client.put(full_input, json=pin, headers={"Idempotency-Key": "pin-2"}))
        assert replay["created"] is False
        assert replay["binding"]["plan_binding_id"] == binding_id
        assert row_count(storage, "platform_verification_plan_bindings", plan_version_id=plan_id) == 1

        # 换内容想偷换同一 Plan 版本的输入：409，且原登记保持原样。
        swapped = json.loads(json.dumps(pin))
        swapped["pin"]["seed"] = 8
        conflict = client.put(full_input, json=swapped, headers={"Idempotency-Key": "pin-3"})
        assert conflict.status_code == 409, conflict.text
        assert checked(client.get(full_input))["pin"]["seed"] == 7

        # 追加 Plan 版本 2：版本 1 的正文与完整输入都不受影响。
        appended = plain(client.post(f"{task_root(scope, task_id)}/plan-versions", json={
            "profile": SIMULATION_PROFILE, "profile_version": 1,
            "resources": {**RESOURCES, "memory_mib": 4096}, "top_module": "fifo",
            "accept_clamp": False, "message": "第二版计划",
        }, headers={"Accept": "application/json"}), 201)
        plan_two = appended["plan"]["plan_version_id"]
        assert appended["plan"]["version"] == 2
        original = plain(client.get(f"{task_root(scope, task_id)}/plan-versions/{plan_id}",
                                   headers={"Accept": "application/json"}))
        assert original["resources"]["memory_mib"] == RESOURCES["memory_mib"]
        assert checked(client.get(full_input))["pin"]["resources"]["memory_mib"] == RESOURCES["memory_mib"]
        assert client.get(f"{task_root(scope, task_id)}/plan-versions/{plan_two}/full-input").status_code == 404


def test_relogin_restores_every_configuration_and_cas_tags(storage) -> None:
    scope, design, _, service = create(storage)
    adopt(service, scope, design)
    url = design_root(scope, design.design_id)
    task_key = f"relogin-{uuid4().hex[:8]}"

    with client_for(storage, scope, full_app=True) as (client, _, _):
        structure, structure_tag = get_ide(client, url + "/structure/draft")
        body = deepcopy(structure["draft"])
        body["blocks"]["b1"]["x"] += 33
        saved_structure = checked(client.put(url + "/structure/draft", json=body,
                                            headers={"If-Match": structure_tag}))
        revision = commit_http(client, url, "p3-relogin-rev")
        task_id, plan_id = new_task(client, scope, design.design_id, task_key)
        draft = save_draft(client, scope, task_id, sim_plus_formal(), draft_pair(client, scope, task_id)[1])
        published = publish(client, scope, task_id, draft_pair(client, scope, task_id)[1], message="重登前发布")
        profile = create_profile(client, scope, "relogin")
        profile_id = profile["profile"]["profile_id"]
        # 第二版只改资源上限（verilator 目录只支持 vcd，波形格式改不动）。
        next_spec = {**PROFILE_SPEC, "resources": {**RESOURCES, "memory_mib": 4096},
                     "notes": "第二个版本"}
        profile_url = f"{ws(scope)}/simulator-profiles/{profile_id}"
        added = checked(client.post(f"{profile_url}/versions",
                                   json={"schema": 1, "spec": next_spec, "message": "加大内存",
                                         "set_default": True},
                                   headers={"If-Match": get_ide(client, profile_url)[1]}), 201)
        assert added["created"] is True and added["version"]["version"] == 2
        binding_url = f"{task_root(scope, task_id)}/binding"
        binding = checked(client.put(binding_url, json={
            "schema": 1, "revision_id": revision, "plan_version_id": plan_id,
            "workflow_version_id": published["version"]["workflow_version_id"],
            "simulator_profile_id": profile_id,
        }, headers={"If-Match": get_ide(client, binding_url)[1]}))
        assert binding["binding_version"] == 1
        stale_draft_tag = draft_pair(client, scope, task_id)[1]
        snapshot = {
            "structure_version": saved_structure["structure_version"],
            "structure_checksum": saved_structure["checksum"],
            "draft_version": draft["version"],
            "draft_checksum": draft["checksum"],
            "graph": as_document(draft["graph"]),
            "workflow_version_id": published["version"]["workflow_version_id"],
            "dag_checksum": published["version"]["dag_checksum"],
            "binding": binding,
            "profile_head": profile["profile"]["head_version"],
            "added_version": added["version"]["version"],
            "added_version_id": added["version"]["profile_version_id"],
        }

    # 新会话 = 刷新/重登：所有配置必须从存储里原样读回，而不是靠进程内缓存。
    with client_for(storage, scope, full_app=True) as (client, sessions, issued), \
            client_for(storage, scope, full_app=True) as (other, _, _):
        structure = checked(client.get(url + "/structure/draft"))
        assert structure["structure_version"] == snapshot["structure_version"]
        assert structure["checksum"] == snapshot["structure_checksum"]

        got, _tag = draft_pair(client, scope, task_id)
        assert got["version"] == snapshot["draft_version"]
        assert got["checksum"] == snapshot["draft_checksum"]
        assert as_document(got["graph"]) == snapshot["graph"]
        assert got["validation"]["valid"] is True and got["validation"]["dag_checksum"] == snapshot["dag_checksum"]

        listing = checked(client.get(f"{task_root(scope, task_id)}/workflow/versions"))
        assert [item["version"] for item in listing["items"]] == [1]
        detail = checked(client.get(f"{task_root(scope, task_id)}/workflow/versions/"
                                    f"{snapshot['workflow_version_id']}"))
        assert detail["dag_checksum"] == snapshot["dag_checksum"]
        assert as_document(detail["graph"]) == snapshot["graph"]

        read_back = checked(client.get(f"{task_root(scope, task_id)}/binding"))
        assert read_back["revision_id"] == snapshot["binding"]["revision_id"]
        assert read_back["plan_version_id"] == snapshot["binding"]["plan_version_id"]
        assert read_back["workflow_version_id"] == snapshot["binding"]["workflow_version_id"]
        assert read_back["simulator_profile_id"] == snapshot["binding"]["simulator_profile_id"]
        assert read_back["checksum"] == snapshot["binding"]["checksum"]
        assert read_back["binding_version"] == snapshot["binding"]["binding_version"]

        listed = checked(client.get(f"{ws(scope)}/simulator-profiles?limit=50"))
        assert [item["profile_id"] for item in listed["items"]] == [profile_id]
        assert listed["items"][0]["head_version"] == snapshot["added_version"]
        versions = checked(client.get(f"{ws(scope)}/simulator-profiles/{profile_id}/versions?limit=20"))
        assert [item["version"] for item in versions["items"]] == [snapshot["added_version"], 1]
        assert versions["items"][0]["spec"]["resources"]["memory_mib"] == 4096
        assert versions["items"][0]["profile_version_id"] == snapshot["added_version_id"]
        assert versions["items"][0]["checksum"] == added["version"]["checksum"]

        # 另一个新会话也读到同一份状态：不是某个客户端的本地缓存。
        other_draft = checked(other.get(f"{task_root(scope, task_id)}/workflow/draft"))
        assert other_draft["checksum"] == snapshot["draft_checksum"]

        # 新会话先写一版推进 head，上一个会话留下的标签才真的作废。
        resumed = save_draft(client, scope, task_id, lint_plus_sim(), draft_pair(client, scope, task_id)[1],
                             message="重登后继续编辑")
        assert resumed["version"] == snapshot["draft_version"] + 1
        rejected = client.put(f"{task_root(scope, task_id)}/workflow/draft",
                              json={"schema": 1, "graph": sim_plus_formal()},
                              headers={"If-Match": stale_draft_tag})
        assert rejected.status_code == 412, rejected.text
        assert row_count(storage, "platform_verification_workflow_draft_versions", task_id=task_id) == 2
        assert get_ide(client, f"{task_root(scope, task_id)}/workflow/draft")[0]["version"] == 2

        # 重登不放开匿名读：会话失效后同一 URL 只能 401。
        client.cookies.clear()
        assert client.get(f"{task_root(scope, task_id)}/workflow/draft").status_code == 401
        assert sessions.resolve(issued.token) is not None
