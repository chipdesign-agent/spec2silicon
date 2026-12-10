"""真实 MySQL 上的 Simulator Profile 存储契约：CAS、只追加版本、指针与隔离。

覆盖 :mod:`app.verification.profile_store` 的 SQL 语义；领域判定（批准目录、
能力越界、clamp、可用性分栏）在 ``tests/unit/test_simulator_profiles.py``。
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.errors import (
    ConflictError,
    InvalidRequestError,
    PreconditionFailedError,
    ResourceNotFoundError,
)
from app.security.scope import ResourceScope
from app.verification.profile_models import (
    ProfileStatus,
    SimulatorProfileSpec,
    VersionStatus,
)
from app.verification.profile_store import SimulatorProfileStore
from tests.support.unified_mysql import isolated_unified_mysql

pytestmark = pytest.mark.storage_docker

ACTOR = "user:it-profiles"


def _now() -> datetime:
    return datetime.now(UTC)


def _scope() -> ResourceScope:
    return ResourceScope.workspace_scope("it-profiles", "chip", f"w-{uuid4().hex[:12]}", ACTOR)


def _spec(**overrides: object) -> SimulatorProfileSpec:
    base: dict[str, object] = {
        "catalogue_profile_id": "verilator",
        "hdl_standard": "systemverilog-2017",
        "trace_format": "vcd",
        "coverage": True,
        "stages": ["simulation", "coverage"],
        "resources": {"cpus": 2, "memory_mib": 4096, "timeout_s": 900},
    }
    base.update(overrides)
    return SimulatorProfileSpec.model_validate(base)


def _derived(spec: SimulatorProfileSpec) -> tuple[str, dict[str, object], dict[str, object]]:
    """按 store 的入参形状给出 (simulator, capabilities, resources)。"""

    return (
        "verilator",
        {"simulator": "verilator", "local_runnable": True, "experimental": False,
         "top_level_lang": "verilog", "trace_formats": [spec.trace_format],
         "coverage": spec.coverage, "stages": [str(s) for s in spec.stages],
         "catalogue_digest": "sha256:" + "a" * 64},
        {"approved": spec.resources.model_dump(mode="json"),
         "requested": spec.resources.model_dump(mode="json"), "clamped": []},
    )


def _create(store: SimulatorProfileStore, *, scope: ResourceScope, name: str,
            spec: SimulatorProfileSpec | None = None):
    body = spec or _spec()
    simulator, capabilities, resources = _derived(body)
    return store.create(
        scope=scope, name=name, display_name=name.title(), description="集成用例",
        spec=body, simulator=simulator, capabilities=capabilities, resources=resources,
        actor=ACTOR, now=_now(),
    )


def _append(store: SimulatorProfileStore, *, scope: ResourceScope, profile_id: str,
            spec: SimulatorProfileSpec, set_default: bool = True,
            expected_version: int | None = None):
    simulator, capabilities, resources = _derived(spec)
    head = expected_version
    if head is None:
        head = store.require(scope=scope, profile_id=profile_id).version
    return store.add_version(
        scope=scope, profile_id=profile_id, spec=spec, simulator=simulator,
        capabilities=capabilities, resources=resources, expected_version=head,
        actor=ACTOR, now=_now(), message=f"v {spec.notes}", set_default=set_default,
    )


@pytest.fixture(scope="module")
def store(tmp_path_factory: pytest.TempPathFactory) -> Iterator[SimulatorProfileStore]:
    # 容器按模块复用：每个用例各自的 scope_key 与名称已经保证互不干扰，
    # 逐用例起 mysql:8.4 只会在低配机器上把「等 60 秒就绪」变成随机基础设施故障。
    root = tmp_path_factory.mktemp("simulator-profiles-mysql")
    with isolated_unified_mysql(root) as fixture:
        yield SimulatorProfileStore(fixture.database)


def test_create_writes_head_and_first_version_atomically(store: SimulatorProfileStore) -> None:
    scope = _scope()
    spec = _spec()
    head, version = _create(store, scope=scope, name="sim-main", spec=spec)
    assert (head.head_version, head.default_version, head.version) == (1, 1, 1)
    assert version.version == 1 and version.checksum == spec.checksum
    assert version.local_runnable is True
    assert version.hdl_standard == "systemverilog-2017"
    reread = store.require(scope=scope, profile_id=head.profile_id)
    assert reread.checksum == head.checksum and reread.has_default
    assert store.get_by_name(scope=scope, name="sim-main").profile_id == head.profile_id
    # head 的 CAS 计数与内容摘要各自独立：读回的行必须能自证摘要。
    assert store.get_version(
        scope=scope, profile_id=head.profile_id,
        profile_version_id=version.profile_version_id,
    ).version == 1


def test_same_name_is_unique_per_scope(store: SimulatorProfileStore) -> None:
    left, right = _scope(), _scope()
    first, _ = _create(store, scope=left, name="sim-dup")
    with pytest.raises(ConflictError, match="同名"):
        _create(store, scope=left, name="sim-dup")
    other, _ = _create(store, scope=right, name="sim-dup")
    assert other.profile_id != first.profile_id
    # 跨 scope 一律 404：既不透露归属，也不给越权改写的机会（412 会确认资源存在）。
    with pytest.raises(ResourceNotFoundError):
        store.require(scope=right, profile_id=first.profile_id)
    with pytest.raises(ResourceNotFoundError):
        store.patch(scope=right, profile_id=first.profile_id, expected_version=1,
                    actor=ACTOR, now=_now(), display_name="越权改名")
    with pytest.raises(ResourceNotFoundError):
        store.add_version(scope=right, profile_id=first.profile_id, spec=_spec(),
                          simulator="verilator", capabilities={}, resources={},
                          expected_version=1, actor=ACTOR, now=_now(), message="越权追加",
                          set_default=True)


def test_add_version_appends_and_dedupes_content(store: SimulatorProfileStore) -> None:
    scope = _scope()
    head, _ = _create(store, scope=scope, name="sim-ver")
    profile_id = head.profile_id
    second_spec = _spec(trace_format="none", coverage=False, stages=["simulation"])
    second, created = _append(store, scope=scope, profile_id=profile_id, spec=second_spec)
    assert created is True and second.version == 2
    assert second.spec.coverage is False and second.local_runnable is True

    replay, again = _append(store, scope=scope, profile_id=profile_id, spec=second_spec)
    assert again is False
    assert replay.profile_version_id == second.profile_version_id
    after = store.require(scope=scope, profile_id=profile_id)
    # 幂等回放不得再推进 CAS，也不得留下空版本。
    assert (after.head_version, after.default_version, after.version) == (2, 2, 2)
    assert len(store.list_versions(scope=scope, profile_id=profile_id)) == 2
    # 版本 1 的正文保持原样：追加式存储不能被后续写入改写。
    first = store.get_version(scope=scope, profile_id=profile_id, version=1)
    assert first.spec.trace_format == "vcd" and first.spec.coverage is True
    assert first.checksum == _spec().checksum


def test_set_default_can_point_at_older_version(store: SimulatorProfileStore) -> None:
    scope = _scope()
    head, _ = _create(store, scope=scope, name="sim-switch")
    profile_id = head.profile_id
    older = _spec(notes="保守配置")
    _append(store, scope=scope, profile_id=profile_id, spec=older)
    _append(store, scope=scope, profile_id=profile_id, spec=_spec(notes="新配置"))
    current = store.require(scope=scope, profile_id=profile_id)
    assert current.default_version == 3
    back = store.patch(scope=scope, profile_id=profile_id, expected_version=current.version,
                       actor=ACTOR, now=_now(), default_version=2)
    assert back.default_version == 2 and back.head_version == 3
    assert back.version == current.version + 1
    # 回指旧版本不产生新版本行，正文仍然来自版本 2。
    assert store.get_version(scope=scope, profile_id=profile_id,
                            version=2).checksum == older.checksum


def test_cas_rejects_stale_writer_and_concurrent_appends(store: SimulatorProfileStore) -> None:
    scope = _scope()
    head, _ = _create(store, scope=scope, name="sim-cas")
    profile_id = head.profile_id
    stale = head.version
    _append(store, scope=scope, profile_id=profile_id, spec=_spec(notes="第一次改"))
    # CAS 基准必须在写入前拿：每次现读 head 的 helper 永远不会冲突，测不到拒绝路径。
    with pytest.raises(PreconditionFailedError):
        _append(store, scope=scope, profile_id=profile_id, spec=_spec(notes="过期写"),
                expected_version=stale)
    with pytest.raises(PreconditionFailedError):
        store.patch(scope=scope, profile_id=profile_id, expected_version=stale,
                    actor=ACTOR, now=_now(), display_name="过期改名")

    current = store.require(scope=scope, profile_id=profile_id).version
    results: list[str] = []
    barrier = threading.Barrier(2)
    lock = threading.Lock()

    def writer(tag: str) -> None:
        barrier.wait()
        try:
            _append(store, scope=scope, profile_id=profile_id, spec=_spec(notes=f"并发 {tag}"),
                    expected_version=current)
        except PreconditionFailedError:
            outcome = f"rejected:{tag}"
        else:
            outcome = f"accepted:{tag}"
        with lock:
            results.append(outcome)

    threads = [threading.Thread(target=writer, args=(tag,)) for tag in ("a", "b")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(item.startswith("accepted") for item in results) == [False, True]
    assert store.require(scope=scope, profile_id=profile_id).head_version == 3


def test_default_pointer_and_retirement_rules(store: SimulatorProfileStore) -> None:
    scope = _scope()
    head, _ = _create(store, scope=scope, name="sim-ptr")
    profile_id = head.profile_id
    _append(store, scope=scope, profile_id=profile_id, spec=_spec(notes="v2"))
    version = store.require(scope=scope, profile_id=profile_id)
    with pytest.raises(ConflictError, match="退役"):
        store.set_version_status(scope=scope, profile_id=profile_id,
                                 version=version.default_version, status=VersionStatus.RETIRED,
                                 expected_version=version.version, actor=ACTOR, now=_now())
    with pytest.raises(InvalidRequestError, match="不存在"):
        store.patch(scope=scope, profile_id=profile_id, expected_version=version.version,
                    actor=ACTOR, now=_now(), default_version=99)
    # 先切默认再退役：退役中的版本不能继续当默认指针目标。
    moved = store.patch(scope=scope, profile_id=profile_id, expected_version=version.version,
                        actor=ACTOR, now=_now(), default_version=1)
    store.set_version_status(scope=scope, profile_id=profile_id, version=2,
                             status=VersionStatus.RETIRED, expected_version=moved.version,
                             actor=ACTOR, now=_now())
    assert store.get_version(scope=scope, profile_id=profile_id,
                            version=2).status is VersionStatus.RETIRED
    retired_head = store.require(scope=scope, profile_id=profile_id)
    with pytest.raises(ConflictError, match="退役"):
        store.patch(scope=scope, profile_id=profile_id, expected_version=retired_head.version,
                    actor=ACTOR, now=_now(), default_version=2)
    # 退役不改正文：历史 Run 仍要能解析出当时的配方。
    assert store.get_version(scope=scope, profile_id=profile_id, version=2).checksum


def test_disable_and_archive_keep_history(store: SimulatorProfileStore) -> None:
    scope = _scope()
    head, _ = _create(store, scope=scope, name="sim-life")
    profile_id = head.profile_id
    disabled = store.patch(scope=scope, profile_id=profile_id, expected_version=head.version,
                           actor=ACTOR, now=_now(), status=ProfileStatus.DISABLED)
    assert disabled.status is ProfileStatus.DISABLED and disabled.version == head.version + 1
    archived = store.patch(scope=scope, profile_id=profile_id, expected_version=disabled.version,
                           actor=ACTOR, now=_now(), status=ProfileStatus.ARCHIVED,
                           description="保留供历史阅读")
    assert archived.status is ProfileStatus.ARCHIVED
    with pytest.raises(ConflictError, match="归档"):
        store.patch(scope=scope, profile_id=profile_id, expected_version=archived.version,
                    actor=ACTOR, now=_now(), status=ProfileStatus.ACTIVE)
    assert store.get_version(scope=scope, profile_id=profile_id, version=1).checksum
    assert store.list(scope=scope, status=ProfileStatus.ARCHIVED)[0].profile_id == profile_id
    assert store.list(scope=scope, status=ProfileStatus.ACTIVE) == ()


def test_list_uses_keyset_cursor_and_bounds(store: SimulatorProfileStore) -> None:
    scope = _scope()
    created = [
        _create(store, scope=scope, name=f"sim-{index}", spec=_spec(notes=f"n{index}"))[0]
        for index in range(5)
    ]
    with pytest.raises(InvalidRequestError, match="limit"):
        store.list(scope=scope, limit=0)
    with pytest.raises(InvalidRequestError, match="limit"):
        store.list(scope=scope, limit=201)
    with pytest.raises(InvalidRequestError, match="游标"):
        store.list(scope=scope, before_profile_id=created[0].profile_id)
    page = store.list(scope=scope, limit=2)
    assert len(page) == 2
    rest = store.list(scope=scope, limit=10,
                      before_updated_at=page[-1].updated_at,
                      before_profile_id=page[-1].profile_id)
    assert {item.profile_id for item in page + rest} == {item.profile_id for item in created}
