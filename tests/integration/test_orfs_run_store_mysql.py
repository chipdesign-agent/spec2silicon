"""``platform_orfs_runs`` 在真实 MySQL 上的契约（迁移 → 写入 → CAS → 读回复核）。

单元层（``tests/unit/test_orfs_run_store.py``）用记录型假库盯 SQL 文本与参数；这一层盯
**真实引擎里究竟能不能落地**：

* ``unified_18_orfs_runs`` 是否真的随统一迁移链建出表，且没有任何列带 DEFAULT 兜底
  —— 一旦漏写必需字段，MySQL 会静默补零，PPA 就会变成假数据；
* ``params`` / ``report_json`` 走 JSON 列往返：浮点与整数的精度不得被 DECIMAL/字符串吞掉；
* 状态机是 CAS：``claim`` 只能有一个赢家，``finish`` 只能落一次终态，历史不被覆盖（红线 6）；
* 所有读写都按 ``scope_key`` 收口：换一个租户既读不到也改不动。

容器由 ``tests/support/unified_mysql.py`` 现场起停，连的是真 MySQL 8.4，不是替身。
"""
from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.persistence.orfs_run_store import OrfsRunRecord, OrfsRunStore
from app.persistence.orfs_experiment_store import OrfsExperimentStore
from app.security.scope import ResourceLevel, ResourceScope
from app.tools.eda.orfs import OrfsPPA, OrfsReport
from app.tools.eda.orfs_experiments import OrfsExperiment, OrfsPolicy, PromotionDecision
from app.tools.eda.orfs_exploration import OrfsObservation
from tests.support.unified_mysql import UnifiedMySQLFixture, isolated_unified_mysql

pytestmark = pytest.mark.storage_docker

ACTOR = "user:it-orfs"
#: tenant id 受 SCOPE_ID_PATTERN 上限 24 约束
TENANT_PREFIX = "it-orfs-"


def _tenant() -> str:
    return TENANT_PREFIX + uuid4().hex[:8]


def _scope(tenant: str) -> ResourceScope:
    return ResourceScope(
        level=ResourceLevel.WORKSPACE, tenant=tenant, project="chip",
        workspace="dev", owner=ACTOR,
    )


def _hex32() -> str:
    return uuid4().hex


def _report(run_id: str) -> OrfsReport:
    return OrfsReport(
        status="OK", run_id=run_id, platform="sky130hd", design="fifo",
        isolation="docker",
        ppa=OrfsPPA(
            instance_area_um2=6795.27, core_area_um2=14589.0, die_area_um2=16040.2,
            utilization=0.46578, stdcell_count=582, sequential_count=149,
            setup_ws_ns=6.10935, hold_ws_ns=0.543765, fmax_hz=257027000.0,
            power_total_w=0.00134123,
        ),
    )


@pytest.fixture(scope="module")
def unified_mysql(tmp_path_factory: pytest.TempPathFactory) -> Iterator[UnifiedMySQLFixture]:
    root = tmp_path_factory.mktemp("orfs-run-store")
    with isolated_unified_mysql(root, unified=True) as opened:
        yield opened


@pytest.fixture
def store(unified_mysql: UnifiedMySQLFixture) -> OrfsRunStore:
    return OrfsRunStore(unified_mysql.database)


def _submit(store: OrfsRunStore, scope: ResourceScope, **overrides: object) -> OrfsRunRecord:
    kwargs: dict[str, object] = {
        "scope": scope, "run_id": _hex32(), "design_id": _hex32(), "revision_id": _hex32(),
        "top_module": "fifo", "platform": "sky130hd", "requested_by": ACTOR,
        "params": {"clock_period_ns": 10.0, "core_utilization": 40},
    }
    kwargs.update(overrides)
    return store.submit(**kwargs)  # type: ignore[arg-type]


def test_unified_migration_creates_table_without_defaults(unified_mysql: UnifiedMySQLFixture) -> None:
    """表必须随迁移链建出来，且任何列都不许有 DEFAULT 兜底。"""
    database = unified_mysql.database
    with database.connection() as conn:
        rows = database.fetch_all(
            conn,
            "SELECT COLUMN_NAME, COLUMN_DEFAULT FROM information_schema.columns "
            "WHERE table_schema=DATABASE() AND table_name='platform_orfs_runs' "
            "ORDER BY ORDINAL_POSITION",
        )
    names = [str(row["COLUMN_NAME"]) for row in rows]
    assert {"run_id", "scope_key", "status", "params_json", "report_json"} <= set(names)
    with_default = [str(row["COLUMN_NAME"]) for row in rows if row["COLUMN_DEFAULT"] is not None]
    assert with_default == []


def test_policy_versions_and_promotion_survive_store_restart(unified_mysql: UnifiedMySQLFixture) -> None:
    from app.errors import ConflictError, ResourceNotFoundError

    scope = _scope(_tenant())
    initial = OrfsPolicy(generator="fixed-neighbors")
    challenger = OrfsPolicy(generator="history-llm", model_identity="test")
    baseline = _hex32()
    experiment = OrfsExperiment(
        experiment_id=_hex32(), scope=scope, actor=ACTOR, design_id=_hex32(), revision_id=_hex32(),
        baseline_run_id=baseline, verification_run_id=_hex32(), verification_manifest_checksum="verification",
        sandbox_image="orfs@sha256:" + "a" * 64, sandbox_resources={"cpus": "2"}, cohort_digest="cohort",
        history=(OrfsObservation(
            run_id=baseline, core_utilization=40, report_checksum="native", ppa=OrfsPPA(),
            route_drc_violations=0, toolchain_pinned=True,
        ),),
        control_policy=initial, challenger_policy=challenger, control=(38, 39, 41),
        challenger=(43, 44, 45), created_at=datetime.now(UTC),
    )
    store = OrfsExperimentStore(unified_mysql.database)
    store.create(experiment)
    with pytest.raises(ConflictError):
        store.create(experiment.model_copy(update={"experiment_id": _hex32()}))
    restarted = OrfsExperimentStore(unified_mysql.database)
    assert restarted.get(scope, experiment.experiment_id) == (experiment, None)
    assert restarted.recent_for_design(scope, experiment.design_id) == [{
        "experiment_id": experiment.experiment_id, "revision_id": experiment.revision_id,
        "state": "active", "created_at": experiment.model_dump(mode="json")["created_at"],
    }]
    assert restarted.recent_for_design(scope, _hex32()) == []
    assert restarted.recent_for_design(_scope(_tenant()), experiment.design_id) == []
    with pytest.raises(ResourceNotFoundError):
        restarted.get(_scope(_tenant()), experiment.experiment_id)
    decision = PromotionDecision(outcome="promoted", reason="verified_fixture")
    assert restarted.finish(experiment, decision)
    assert not store.finish(experiment, PromotionDecision(outcome="retained", reason="stale"))
    assert store.champion(scope, experiment.cohort_digest) == challenger
    assert store.get(scope, experiment.experiment_id) == (experiment, decision)
    assert store.recent_for_design(scope, experiment.design_id)[0]["state"] == "terminal"
    assert experiment not in restarted.active()


def test_round_trip_keeps_report_numbers_exact(store: OrfsRunStore) -> None:
    """写入 → 读回必须逐值相等：JSON 列不得把浮点截成 0 或字符串。"""
    scope = _scope(_tenant())
    submitted = _submit(store, scope)
    assert submitted.status == "pending"
    assert submitted.report is None

    assert store.claim(scope=scope, run_id=submitted.run_id) is True
    finished = store.finish(
        scope=scope, run_id=submitted.run_id, status="succeeded", report=_report(submitted.run_id),
    )
    assert finished is True

    row = store.get(scope=scope, run_id=submitted.run_id)
    assert row is not None and row.status == "succeeded"
    assert row.report is not None
    ppa = row.report.ppa
    assert ppa is not None
    assert ppa.instance_area_um2 == 6795.27
    assert ppa.utilization == 0.46578
    assert ppa.stdcell_count == 582
    assert ppa.fmax_hz == 257027000.0
    assert ppa.power_total_w == 0.00134123
    # 口径字段随报告一起落地，读回仍是非签核
    assert row.report.signoff is False
    assert row.report.simulation_pass is False
    assert row.params["clock_period_ns"] == 10.0


def test_claim_is_single_winner_and_finish_is_once(store: OrfsRunStore) -> None:
    """CAS：第二个领取者必须失败；终态只能落一次，历史不被覆盖（红线 6）。"""
    scope = _scope(_tenant())
    submitted = _submit(store, scope)

    assert store.claim(scope=scope, run_id=submitted.run_id) is True
    assert store.claim(scope=scope, run_id=submitted.run_id) is False

    assert store.finish(
        scope=scope, run_id=submitted.run_id, status="succeeded", report=_report(submitted.run_id),
    ) is True
    # 已终态：再来一次 failed 必须被拒，且原报告保持不变
    assert store.finish(scope=scope, run_id=submitted.run_id, status="failed", reason="重试") is False
    row = store.get(scope=scope, run_id=submitted.run_id)
    assert row is not None
    assert row.status == "succeeded"
    assert row.reason == ""
    assert row.report is not None and row.report.ppa is not None


def test_other_tenant_cannot_read_or_mutate(store: OrfsRunStore) -> None:
    """跨租户：读不到、领不走、改不动。"""
    owner = _scope(_tenant())
    intruder = _scope(_tenant())
    submitted = _submit(store, owner)

    assert store.get(scope=intruder, run_id=submitted.run_id) is None
    assert store.list_recent(scope=intruder, limit=10) == []
    assert store.claim(scope=intruder, run_id=submitted.run_id) is False
    assert store.finish(scope=intruder, run_id=submitted.run_id, status="failed", reason="越权") is False
    # 原作用域仍然可见且仍是 pending
    row = store.get(scope=owner, run_id=submitted.run_id)
    assert row is not None and row.status == "pending"


def test_abandon_running_only_reclaims_claimed_rows(store: OrfsRunStore) -> None:
    """后台线程丢失时：running 被回收为 failed，pending 不受影响。"""
    scope = _scope(_tenant())
    stranded = _submit(store, scope)
    pending = _submit(store, scope)
    assert store.claim(scope=scope, run_id=stranded.run_id) is True

    reclaimed = store.abandon_running(scope=scope, older_than=datetime.now(UTC), reason="worker 掉线")
    assert reclaimed == 1

    row = store.get(scope=scope, run_id=stranded.run_id)
    assert row is not None
    assert row.status == "failed"
    assert row.reason == "worker 掉线"
    assert row.report is None
    # 未被领取的行不得被误杀
    untouched = store.get(scope=scope, run_id=pending.run_id)
    assert untouched is not None and untouched.status == "pending"


def test_list_recent_is_bounded_and_newest_first(store: OrfsRunStore) -> None:
    """列表按作用域收口、有上界，且不把别人的行混进来。"""
    scope = _scope(_tenant())
    other = _scope(_tenant())
    base = datetime.now(UTC)
    for index in range(3):
        _submit(store, scope, created_at=base + timedelta(seconds=index * 60))
    _submit(store, other)

    mine = store.list_recent(scope=scope, limit=2)
    assert len(mine) == 2
    assert all(row.scope_key == scope.scope_key for row in mine)
    assert mine[0].created_at > mine[1].created_at
