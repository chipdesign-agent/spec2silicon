"""容器回收归属判定的单元测试（``app/sandbox/reclaim.py``）。

这一层是纯选择逻辑，不执行任何 docker 命令，因此可以在没有 Docker 的环境里
全部跑完；``scripts/reclaim_containers.py`` 只负责把真实 ``docker ps -a`` 投影成
``ContainerRow`` 再调用这里的函数。
"""
from __future__ import annotations

from app.sandbox.reclaim import (
    COMPOSE_LABEL,
    ContainerRow,
    ImageRow,
    ownership,
    select_orphan_anonymous_volumes,
    select_reclaimable,
    select_superseded_frozen_images,
)


def row(
    name: str,
    *,
    image: str = "cda-eda:6.9",
    state: str = "exited",
    managed: bool = False,
    created_at: str = "2026-12-13 10:00:00 +0000 UTC",
    compose_project: str | None = None,
) -> ContainerRow:
    """构造一行 ``docker ps -a`` 投影；compose_project 模拟 compose 归属标签。"""
    return ContainerRow(
        container_id=f"id-{name}",
        name=name,
        image=image,
        state=state,
        managed=managed,
        created_at=created_at,
        compose_managed=compose_project is not None,
    )


def test_compose_labeled_container_is_never_owned():
    """带 com.docker.compose.project 标签的栈即使跑 cda-* 镜像也不入选（护栏）。"""
    assert COMPOSE_LABEL == "com.docker.compose.project"
    app_stack = row("cda-v3", image="cda-app:1.0", compose_project="cda-app")
    assert ownership(app_stack) is None

    # 命名前缀命中也不算：compose 生命周期优先于本工具的归属判定。
    prefixed = row("cda-task-77", image="mysql:8.4", compose_project="cda-app")
    assert ownership(prefixed) is None

    plan = select_reclaimable(
        [app_stack, prefixed],
        include_running=True,
    )
    assert plan.selected == ()
    assert plan.foreign == 2


def test_isolated_stack_prefixes_are_owned():
    """serve_unified_isolated.py / 手工排障留下的一次性实例必须可见。"""
    cases = {
        "cda-uni-mysql-4a8056c82e51": "name:cda-uni",
        "cda-uni-minio-4a8056c82e51": "name:cda-uni",
        "cda-diag-mysql": "name:cda-diag",
        "cda-unified-it-abcdef123456": "name:cda-unified-it",
        "cda-task-20261213": "name:cda-task",
    }
    for name, evidence in cases.items():
        image = "mysql:8.4" if name.startswith(("cda-uni-mysql", "cda-diag")) else "cda-eda:6.9"
        assert ownership(row(name, image=image)) == evidence, name


def test_cda_uni_prefix_does_not_swallow_cda_unified():
    """``cda-uni-`` 与 ``cda-unified-`` 是两个家族，前缀不能互相吞掉。"""
    assert ownership(row("cda-unrelated", image="mysql:8.4")) is None
    assert ownership(row("cda-unified-x", image="mysql:8.4")) is None


def test_managed_label_is_enough_evidence():
    labeled = row("cda-j4-a1-f1", image="cda-eda:unified-frozen-fifo-v6", managed=True)
    assert ownership(labeled) == "label:cda.managed"


def test_own_image_prefix_is_enough_evidence():
    assert ownership(row("scratch-box", image="cda-eda:6.9")) == "image:cda-*"


def test_protected_storage_names_and_third_party_are_ignored():
    for name, image in (
        ("cda-storage-mysql", "mysql:8.4"),
        ("cda-storage-minio", "bitnamilegacy/minio:latest"),
        ("cda-app-web", "cda-app:1.0"),
        ("cda-eda-seed", "cda-eda:6.9"),
        ("nginx", "nginx:latest"),
        ("postgres", "postgres:16"),
    ):
        assert ownership(row(name, image=image)) is None, name


def test_running_containers_need_explicit_opt_in():
    rows = [
        row("cda-task-running", state="running"),
        row("cda-task-dead", state="exited"),
    ]
    default = select_reclaimable(rows)
    assert [r.name for r in default.selected] == ["cda-task-dead"]
    assert [r.name for r in default.running] == ["cda-task-running"]

    forced = select_reclaimable(rows, include_running=True)
    assert sorted(r.name for r in forced.selected) == ["cda-task-dead", "cda-task-running"]


def test_keep_retains_the_newest_exited_rows():
    rows = [
        row("cda-task-old", created_at="2026-12-01 08:00:00 +0000 UTC"),
        row("cda-task-mid", created_at="2026-12-11 08:00:00 +0000 UTC"),
        row("cda-task-new", created_at="2026-12-13 08:00:00 +0000 UTC"),
        row("cda-task-unparseable", created_at=""),
    ]
    plan = select_reclaimable(rows, keep=1)
    assert [r.name for r in plan.retained] == ["cda-task-new"]
    assert sorted(r.name for r in plan.selected) == [
        "cda-task-mid",
        "cda-task-old",
        "cda-task-unparseable",
    ]


def test_keep_rejects_negative_values():
    try:
        select_reclaimable([row("cda-task-1")], keep=-1)
    except ValueError as exc:
        assert "keep" in str(exc)
    else:  # pragma: no cover - 只在回归时走到
        raise AssertionError("keep 负数必须抛 ValueError")


def test_plan_describe_uses_names_not_ids():
    plan = select_reclaimable([row("cda-task-a"), row("nginx", image="nginx:latest")])
    assert plan.describe() == {
        "selected": ["cda-task-a"],
        "retained": [],
        "running": [],
        "owned": 1,
        "foreign": 1,
    }


def test_only_superseded_frozen_image_tags_are_selected():
    rows = [
        ImageRow(image_id="sha-a", repository="cda-eda", tag="6.9"),
        ImageRow(image_id="sha-v6", repository="cda-eda", tag="unified-frozen-fifo-v6"),
        ImageRow(image_id="sha-v7", repository="cda-eda", tag="unified-frozen-fifo-v7"),
        ImageRow(image_id="sha-v10", repository="cda-eda", tag="unified-frozen-fifo-v10"),
        ImageRow(image_id="sha-oss", repository="openroad", tag="latest"),
    ]
    stale = select_superseded_frozen_images(rows)
    assert sorted(row.reference for row in stale) == [
        "cda-eda:unified-frozen-fifo-v6",
        "cda-eda:unified-frozen-fifo-v7",
    ]


def test_single_frozen_tag_family_keeps_everything():
    rows = [ImageRow(image_id="sha-v6", repository="cda-eda", tag="unified-frozen-fifo-v6")]
    assert select_superseded_frozen_images(rows) == ()


def test_anonymous_volume_selection_skips_named_and_in_use():
    anonymous = "a" * 64
    other = "b" * 64
    picked = select_orphan_anonymous_volumes(
        [anonymous, other, "cda-storage-data", "short"],
        in_use=frozenset({other}),
    )
    assert picked == (anonymous,)
