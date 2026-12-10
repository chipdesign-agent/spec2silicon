"""真实 MySQL + MinIO 的 Run ↔ Revision 绑定契约（阶段十三 P0-C）。

覆盖总纲 §4.1/§5 与绑定文档 §2.1/§4：
* 绑定只 INSERT，PK 是 ``run_id``，同一 revision 可有 N 个 run（表上没有以 revision
  为单列的唯一键），同 ``run_id`` 重放幂等、内容不同即 409；
* 行内 ``run_overrides_json`` 足以复算 ``binding_checksum``（L2 不依赖 payload）；
* 篡改行内任一字段或 payload 三键不符，一律抛完整性/冲突错误，不返回"看起来能用"的绑定。

每个用例使用唯一 design_id，``finally`` 只删除自己写入的行。
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest

from app.design.binding import (
    BindingStore,
    DesignBindingRef,
    RunBindingService,
    build_binding,
    config_hash_for,
)
from app.design.models import DesignDraftBody, DesignRecord
from app.design.service import DesignService
from app.design.store import DesignStore
from app.errors import ArtifactIntegrityError, ConflictError, ResourceNotFoundError
from app.models.design_snapshot import RunConfigOverrides, SimulationOverrides
from app.security.scope import ResourceScope
from tests.support.mysql_env import OpenTestStorage, open_test_storage

pytestmark = pytest.mark.storage_docker

ENTRY_TEXT = "module fifo(input clk); endmodule\n"
ACTOR = "service:cda-v2"


def _scope() -> ResourceScope:
    return ResourceScope.workspace_scope("it-dm", "proj", f"w-{uuid.uuid4().hex[:8]}", ACTOR)


def _now() -> datetime:
    return datetime.now(UTC)


def _record(design_id: str, scope: ResourceScope) -> DesignRecord:
    now = _now()
    return DesignRecord(
        design_id=design_id,
        scope=scope,
        design_key="fifo",
        source="user",
        status="active",
        display_name="FIFO",
        top_module="fifo",
        head_revision_id=None,
        head_seq=0,
        draft_version=0,
        draft_checksum=None,
        created_by="user:it-dm",
        created_at=now,
        updated_at=now,
    )


def _body(design_id: str) -> DesignDraftBody:
    return DesignDraftBody.model_validate(
        {
            "schema": 3,
            "design_id": design_id,
            "top_module": "fifo",
            "entry_file": "rtl/fifo.sv",
            "files": [{"path": "rtl/fifo.sv", "text": ENTRY_TEXT}],
            "include_dirs": ["."],
            "parameters": {"DATA_WIDTH": 8, "DEPTH": 16},
            "design_configuration": {"verification_package": "legacy"},
        }
    )


def _purge(opened: OpenTestStorage, design_id: str) -> None:
    with opened.platform.transaction() as conn:
        opened.platform.execute(
            conn, "DELETE FROM platform_run_design_bindings WHERE design_id = %s", (design_id,)
        )
        opened.platform.execute(
            conn, "DELETE FROM platform_design_revisions WHERE design_id = %s", (design_id,)
        )
        opened.platform.execute(conn, "DELETE FROM platform_designs WHERE design_id = %s", (design_id,))


class Fixture:
    def __init__(self, opened: OpenTestStorage, scope: ResourceScope) -> None:
        self.opened = opened
        self.scope = scope
        self.design_id = uuid.uuid4().hex
        self.store = DesignStore(opened.platform)
        self.service = DesignService(self.store, opened.store)
        self.design = self.store.create(_record(self.design_id, scope), draft=_body(self.design_id))
        self.revision = self.service.commit(
            scope=scope, design=self.design, body=_body(self.design_id),
            expected_draft_version=0, actor=ACTOR, now=_now(), message="init",
        ).revision
        self.snapshot = self.service.read_revision(
            scope=scope, revision_id=self.revision.design_revision_id
        )
        self.bindings = BindingStore(opened.platform)

    def binding(self, run_id: str, overrides: RunConfigOverrides | None = None):
        return build_binding(
            run_id=run_id, snapshot=self.snapshot, overrides=overrides,
            created_by=ACTOR, created_at=_now(),
        )


def _execute(opened: OpenTestStorage, sql: str, params: tuple[object, ...]) -> None:
    with opened.platform.transaction() as conn:
        opened.platform.execute(conn, sql, params)


def test_binding_row_is_idempotent_and_indexable_by_revision(tmp_path) -> None:
    opened = open_test_storage(tmp_path / "artifacts")
    scope = _scope()
    fx = Fixture(opened, scope)
    try:
        first = fx.binding("it-bind-0001")
        inserted = fx.bindings.insert(first)
        assert inserted.created is True
        assert inserted.binding.binding_checksum == first.binding_checksum

        # 同 run_id 同内容重放：幂等，不新增行。
        replay = fx.bindings.insert(fx.binding("it-bind-0001"))
        assert replay.created is False and replay.binding.run_id == "it-bind-0001"

        # 同 run_id 不同内容：409，绝不覆盖已有承诺。
        with pytest.raises(ConflictError):
            fx.bindings.insert(fx.binding(
                "it-bind-0001",
                overrides=RunConfigOverrides(simulation=SimulationOverrides(seed=99)),
            ))

        # 同一 revision 可以被 N 个 run 引用：表上没有以 revision 为单列的唯一键。
        second = fx.bindings.insert(fx.binding("it-bind-0002")).binding
        by_revision = fx.bindings.get_by_revision(
            scope=scope, design_revision_id=fx.revision.design_revision_id
        )
        assert [row.run_id for row in by_revision] == ["it-bind-0002", "it-bind-0001"]
        assert [row.config_hash for row in by_revision] == [second.config_hash, first.config_hash]
        assert [len(row.inputs) for row in by_revision] == [1, 1]

        with opened.platform.connection() as conn:
            rows = opened.platform.fetch_all(
                conn,
                "SELECT INDEX_NAME, COLUMN_NAME, NON_UNIQUE FROM information_schema.statistics "
                " WHERE table_schema = DATABASE() AND table_name = 'platform_run_design_bindings'",
            )
        unique = {
            (str(row["INDEX_NAME"]), str(row["COLUMN_NAME"]))
            for row in rows
            if int(row["NON_UNIQUE"]) == 0
        }
        assert unique == {("PRIMARY", "run_id")}
    finally:
        _purge(opened, fx.design_id)


def test_binding_row_round_trip_recomputes_checksum(tmp_path) -> None:
    opened = open_test_storage(tmp_path / "artifacts")
    scope = _scope()
    fx = Fixture(opened, scope)
    try:
        overrides = RunConfigOverrides(
            simulation=SimulationOverrides(seed=7, timeout_s=600, waves=True, coverage=True),
            enabled_eda_stages=("sim", "coverage", "formal"),
            execution_target="default@verilator",
            resource_profile="medium",
            llm_mode="replay",
        )
        binding = fx.binding("it-bind-0010", overrides=overrides)
        assert binding.config_hash == config_hash_for(fx.revision.design_config_hash, overrides)
        fx.bindings.insert(binding)

        row = fx.bindings.get(run_id="it-bind-0010", scope=scope)
        assert row is not None
        # run_overrides_json 必须是完整规范形式：L2 只用它复算，不读 payload。
        assert row.run_overrides.payload() == overrides.payload()
        assert row.run_overrides.payload()["enabled_eda_stages"] == ["coverage", "formal", "sim"]
        assert row.recompute_checksum() == row.binding_checksum == binding.binding_checksum
        assert row.payload()["inputs"] == binding.payload()["inputs"]
        assert row.manifest_ref == binding.manifest_ref

        by_design = fx.bindings.list_by_design(scope=scope, design_id=fx.design_id)
        assert [item.run_id for item in by_design] == ["it-bind-0010"]
    finally:
        _purge(opened, fx.design_id)


def test_verify_passes_and_detects_row_tampering(tmp_path) -> None:
    opened = open_test_storage(tmp_path / "artifacts")
    scope = _scope()
    fx = Fixture(opened, scope)
    try:
        binding = fx.binding("it-bind-0020")
        fx.bindings.insert(binding)
        verifier = RunBindingService(designs=fx.service, bindings=fx.bindings)

        verified = verifier.verify(run_id="it-bind-0020", scope=scope, reference=binding.reference())
        assert verified.binding.binding_checksum == binding.binding_checksum
        assert verified.snapshot.revision.design_revision_id == fx.revision.design_revision_id

        # 篡改行内列：复算与记录的 checksum 不符 → 完整性错误。
        _execute(
            opened,
            "UPDATE platform_run_design_bindings SET top_module = %s WHERE run_id = %s",
            ("uart", "it-bind-0020"),
        )
        with pytest.raises(ArtifactIntegrityError, match="checksum"):
            verifier.verify(run_id="it-bind-0020", scope=scope, reference=binding.reference())
    finally:
        _purge(opened, fx.design_id)


def test_verify_rejects_reference_mismatch_and_missing_row(tmp_path) -> None:
    opened = open_test_storage(tmp_path / "artifacts")
    scope = _scope()
    fx = Fixture(opened, scope)
    try:
        binding = fx.binding("it-bind-0030")
        fx.bindings.insert(binding)
        verifier = RunBindingService(designs=fx.service, bindings=fx.bindings)

        forged = DesignBindingRef(
            design_revision_id=binding.design_revision_id,
            snapshot_hash="sha256:" + "0" * 64,
            binding_checksum=binding.binding_checksum,
        )
        with pytest.raises(ConflictError):
            verifier.verify(run_id="it-bind-0030", scope=scope, reference=forged)

        with pytest.raises(ResourceNotFoundError, match="绑定不存在"):
            verifier.verify(run_id="it-bind-9999", scope=scope, reference=binding.reference())

        # 另一个 scope 看不到这一行：绑定按 scope_key 隔离。
        other = ResourceScope.workspace_scope("it-dm", "proj", "w-other", ACTOR)
        assert fx.bindings.get(run_id="it-bind-0030", scope=other) is None
    finally:
        _purge(opened, fx.design_id)
