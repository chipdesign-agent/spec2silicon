"""Simulator Profile 领域层单测：批准目录解析、版本不变量与启停判定。

存储层（CAS/唯一键/分页）在 ``tests/integration/test_simulator_profiles_mysql.py``
用真实 MySQL 覆盖；这里只测不依赖数据库的部分。
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.errors import (
    ArtifactIntegrityError,
    ConflictError,
    InvalidRequestError,
    UnsupportedToolError,
)
from app.scheduling.models import ResourceLimits, ResourceRequest
from app.security.scope import ResourceScope
from app.verification.profile_models import (
    PROFILE_RESOURCE_CEILING,
    ProfileStatus,
    ProfileVersionRecord,
    SimulatorProfileRecord,
    SimulatorProfileSpec,
    VersionStatus,
    profile_findings,
    profile_head_digest,
    resolve_profile_spec,
)
from app.verification.profile_service import (
    AVAILABILITY_NOT_READY,
    AVAILABILITY_READY,
    AVAILABILITY_UNKNOWN,
    SimulatorProfileService,
    hdl_standards_for,
)
from app.verification.profile_store import _profile, _version

NOW = datetime(2026, 12, 5, 8, 30, tzinfo=UTC)
ACTOR = "user:alice"


def scope() -> ResourceScope:
    return ResourceScope.workspace_scope("acme", "chip", "main", ACTOR)


def make_spec(**overrides: object) -> SimulatorProfileSpec:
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


class FakeStore:
    """只满足服务层读取需要；写入路径交给集成测试。"""

    def __init__(self, *, head: SimulatorProfileRecord | None = None) -> None:
        self.head = head
        self.versions: dict[int, ProfileVersionRecord] = {}
        self.list_calls: list[dict[str, object]] = []

    def require(self, *, scope: ResourceScope, profile_id: str) -> SimulatorProfileRecord:
        if self.head is None or self.head.profile_id != profile_id:
            raise ConflictError("不存在")
        return self.head

    def get(self, *, scope: ResourceScope, profile_id: str) -> SimulatorProfileRecord | None:
        return self.head if self.head and self.head.profile_id == profile_id else None

    def get_version(
        self,
        *,
        scope: ResourceScope,
        profile_id: str,
        profile_version_id: str | None = None,
        version: int | None = None,
    ) -> ProfileVersionRecord | None:
        return self.versions.get(version or 0)

    def list_versions(self, **kwargs: object) -> tuple[ProfileVersionRecord, ...]:
        return tuple(self.versions[key] for key in sorted(self.versions, reverse=True))

    def list(self, **kwargs: object) -> tuple[SimulatorProfileRecord, ...]:
        self.list_calls.append(dict(kwargs))
        return (self.head,) if self.head else ()


def head_record(**overrides: object) -> SimulatorProfileRecord:
    payload: dict[str, object] = {
        "profile_id": "a" * 32,
        "scope": scope(),
        "name": "sim-verilator",
        "display_name": "Verilator 默认",
        "description": "行/翻转覆盖率",
        "status": ProfileStatus.ACTIVE,
        "default_version": 1,
        "head_version": 3,
        "version": 7,
        "checksum": "",
        "created_by": ACTOR,
        "created_at": NOW,
        "updated_by": ACTOR,
        "updated_at": NOW,
    }
    payload.update(overrides)
    if not payload["checksum"]:
        payload["checksum"] = profile_head_digest(**{
            key: payload[key] for key in (
                "name", "display_name", "description", "status", "default_version",
                "head_version")
        })
    return SimulatorProfileRecord(**payload)  # type: ignore[arg-type]


def version_record(spec: SimulatorProfileSpec, **overrides: object) -> ProfileVersionRecord:
    resolved = resolve_profile_spec(spec)
    payload: dict[str, object] = {
        "profile_version_id": "b" * 32,
        "profile_id": "a" * 32,
        "scope": scope(),
        "version": 1,
        "spec": spec,
        "simulator": resolved.simulator,
        "hdl_standard": spec.hdl_standard,
        "capabilities": resolved.capabilities(),
        "resources": resolved.resources_payload(),
        "status": VersionStatus.ACTIVE,
        "checksum": spec.checksum,
        "message": "初始版本",
        "created_by": ACTOR,
        "created_at": NOW,
    }
    payload.update(overrides)
    return ProfileVersionRecord(**payload)  # type: ignore[arg-type]


# ------------------------------------------------------------------ 正文契约


def test_spec_requires_simulation_stage() -> None:
    with pytest.raises(ValidationError, match="simulation"):
        make_spec(stages=["lint"])


def test_spec_rejects_unknown_stage_and_duplicates() -> None:
    with pytest.raises(ValidationError, match="允许列表"):
        make_spec(stages=["simulation", "openroad"])
    with pytest.raises(ValidationError, match="重复"):
        make_spec(stages=["simulation", "simulation"])


def test_spec_stage_order_does_not_change_checksum() -> None:
    left = make_spec(stages=["simulation", "coverage"])
    right = make_spec(stages=["coverage", "simulation"])
    assert left.checksum == right.checksum
    assert left.stages == right.stages


def test_spec_has_no_argv_entrypoint_at_all() -> None:
    """客户端连「带参数」的字段名都不存在；多写一律 422，不是被忽略。"""

    for injected in ("compile_args", "sim_args", "extra_args", "argv", "command",
                     "shell", "script", "image", "host_path", "makefile"):
        with pytest.raises(ValidationError):
            make_spec(**{injected: ["rm -rf /"]})


def test_spec_bounds_on_free_text_and_provider_ref() -> None:
    with pytest.raises(ValidationError):
        make_spec(notes="x" * 501)
    with pytest.raises(ValidationError):
        make_spec(provider_id="bad provider; rm -rf /")
    assert make_spec(provider_id="vcshome-01").provider_id == "vcshome-01"


def test_spec_rejects_unknown_hdl_standard_and_bad_catalogue_id() -> None:
    with pytest.raises(ValidationError):
        make_spec(hdl_standard="verilog-1995")
    with pytest.raises(ValidationError):
        make_spec(catalogue_profile_id="Verilator")


# ------------------------------------------------------------- catalogue 解析


def test_resolve_locks_simulator_from_catalogue() -> None:
    resolved = resolve_profile_spec(make_spec())
    assert resolved.simulator == "verilator"
    assert resolved.local_runnable is True
    assert resolved.experimental is False
    assert resolved.stages == ("coverage", "simulation")
    assert resolved.trace_formats == ("vcd",)


def test_resolve_none_trace_produces_no_waveform_promise() -> None:
    resolved = resolve_profile_spec(make_spec(trace_format="none", coverage=False,
                                             stages=["simulation"]))
    assert resolved.trace_formats == ()
    assert resolved.capabilities()["trace_formats"] == []


def test_resolve_rejects_unregistered_catalogue_id() -> None:
    """未登记配方必须 UNSUPPORTED，不能悄悄退回 verilator。"""

    with pytest.raises(UnsupportedToolError):
        resolve_profile_spec(make_spec(catalogue_profile_id="gha-priv"))


def test_resolve_rejects_capability_beyond_catalogue() -> None:
    with pytest.raises(UnsupportedToolError):
        resolve_profile_spec(make_spec(catalogue_profile_id="icarus", coverage=False,
                                      trace_format="vcd", stages=["simulation"]))
    with pytest.raises(UnsupportedToolError):
        resolve_profile_spec(make_spec(catalogue_profile_id="icarus", coverage=True,
                                      trace_format="none", stages=["simulation"]))


def test_resolve_rejects_hdl_language_family_mismatch() -> None:
    """vhdl 标准配 verilog 配方：写入就拒，不等运行期才发现。"""

    with pytest.raises(InvalidRequestError):
        resolve_profile_spec(make_spec(hdl_standard="vhdl-93"))
    with pytest.raises(InvalidRequestError):
        resolve_profile_spec(make_spec(catalogue_profile_id="questa-experimental",
                                      hdl_standard="vhdl-2008", trace_format="none",
                                      coverage=False, stages=["simulation"],
                                      provider_id="questa-lab"))


def test_resolve_clamps_resources_and_records_deviation() -> None:
    requested = make_spec(resources=ResourceRequest(cpus=8, memory_mib=16384, timeout_s=3600))
    tight = ResourceLimits(max_cpus=2, max_memory_mib=2048, max_timeout_s=600)
    resolved = resolve_profile_spec(requested, limits=tight)
    assert resolved.resources == ResourceRequest(cpus=2, memory_mib=2048, timeout_s=600)
    assert resolved.requested_resources == requested.resources
    fields = {str(entry["field"]) for entry in resolved.clamped}
    assert fields == {"cpus", "memory_mib", "timeout_s"}
    assert all(entry["approved"] < entry["requested"] for entry in resolved.clamped)


def test_findings_require_provider_for_experimental() -> None:
    spec = make_spec(catalogue_profile_id="questa-experimental", hdl_standard="verilog-2005",
                     trace_format="none", coverage=False, stages=["simulation"])
    resolved = resolve_profile_spec(spec)
    assert resolved.local_runnable is False
    assert [item.code for item in profile_findings(spec, resolved)] == ["provider_required"]
    bound = spec.model_copy(update={"provider_id": "questa-lab"})
    assert profile_findings(bound, resolve_profile_spec(bound)) == ()


def test_findings_reject_coverage_stage_without_capability() -> None:
    spec = make_spec(coverage=False, trace_format="none", stages=["simulation", "coverage"])
    resolved = resolve_profile_spec(spec)
    codes = [(item.level, item.code) for item in profile_findings(spec, resolved)]
    assert ("error", "coverage_unsupported") in codes


def test_findings_surface_clamp_as_warning_not_error() -> None:
    spec = make_spec(resources=ResourceRequest(cpus=8, memory_mib=16384, timeout_s=3600))
    resolved = resolve_profile_spec(spec, limits=ResourceLimits(
        max_cpus=4, max_memory_mib=8192, max_timeout_s=1800))
    codes = [(item.level, item.code) for item in profile_findings(spec, resolved)]
    assert codes and all(level == "warning" for level, _ in codes)


# ------------------------------------------------------------- 记录不变量


def test_head_checksum_covers_mutable_metadata_only() -> None:
    record = head_record()
    assert record.checksum == record.expected_checksum
    assert record.has_default is True
    assert head_record(default_version=0).has_default is False
    assert head_record(display_name="改名").checksum != record.checksum


def test_head_rejects_tampered_checksum_and_bad_pointer() -> None:
    with pytest.raises(ValueError, match="checksum"):
        head_record(checksum="sha256:" + "0" * 64)
    with pytest.raises(ValueError, match="越过 head"):
        head_record(default_version=4, head_version=3)
    with pytest.raises(ValueError, match="不能为负"):
        head_record(head_version=-1)


def test_version_record_rejects_content_mismatch() -> None:
    spec = make_spec()
    with pytest.raises(ValueError, match="checksum"):
        version_record(spec, checksum="sha256:" + "1" * 64)
    with pytest.raises(ValueError, match="仿真器"):
        version_record(spec, simulator="questa")
    with pytest.raises(ValueError, match="HDL"):
        version_record(spec, hdl_standard="verilog-2001")
    with pytest.raises(ValueError, match="资源"):
        version_record(spec, resources={"approved": {"cpus": 4, "memory_mib": 512,
                                                    "timeout_s": 30}})


def test_version_payload_exposes_evidence_fields() -> None:
    record = version_record(make_spec())
    payload = record.payload()
    assert payload["checksum"] == record.checksum
    assert payload["config"]["catalogue_profile_id"] == "verilator"
    assert payload["capabilities"]["local_runnable"] is True
    assert record.local_runnable is True


def test_store_row_readers_fail_closed_on_drift() -> None:
    """读路径不重算 catalogue，但行内自相矛盾必须抛完整性错误。"""

    spec = make_spec()
    resolved = resolve_profile_spec(spec)
    import json

    row = {
        "profile_version_id": "b" * 32, "profile_id": "a" * 32, "scope_key": scope().scope_key,
        "version": 1, "simulator": resolved.simulator, "hdl_standard": spec.hdl_standard,
        "config_json": json.dumps(spec.payload()),
        "capabilities_json": json.dumps(resolved.capabilities()),
        "resources_json": json.dumps(resolved.resources_payload()),
        "status": "active", "checksum": spec.checksum, "message": "",
        "created_by": ACTOR, "created_at": NOW,
    }
    assert _version(row, scope()).checksum == spec.checksum
    with pytest.raises(ArtifactIntegrityError, match="checksum"):
        _version({**row, "checksum": "sha256:" + "9" * 64}, scope())
    with pytest.raises(ArtifactIntegrityError, match="JSON"):
        _version({**row, "config_json": "{"}, scope())
    with pytest.raises(ArtifactIntegrityError, match="状态"):
        _version({**row, "status": "deleted"}, scope())

    head = {
        "profile_id": "a" * 32, "scope_key": scope().scope_key, "name": "n",
        "display_name": "d", "description": "", "status": "active", "default_version": 1,
        "head_version": 1, "version": 1, "checksum": "",
        "created_by": ACTOR, "created_at": NOW, "updated_by": ACTOR, "updated_at": NOW,
    }
    head["checksum"] = profile_head_digest(
        name="n", display_name="d", description="", status="active",
        default_version=1, head_version=1,
    )
    assert _profile(head, scope()).version == 1
    with pytest.raises(ArtifactIntegrityError, match="状态"):
        _profile({**head, "status": "unknown"}, scope())
    with pytest.raises(ArtifactIntegrityError, match="不自洽"):
        _profile({**head, "checksum": "sha256:" + "0" * 64}, scope())
    with pytest.raises(ArtifactIntegrityError, match="不自洽"):
        _profile({**head, "default_version": 2}, scope())
    with pytest.raises(ArtifactIntegrityError, match="时间"):
        _profile({**head, "created_at": None}, scope())


# ----------------------------------------------------------------- 服务层


def test_service_preview_separates_structure_from_environment() -> None:
    service = SimulatorProfileService(FakeStore())  # type: ignore[arg-type]
    report = service.preview(spec=make_spec())
    assert report.valid is True
    assert report.availability == AVAILABILITY_UNKNOWN
    assert [item.code for item in report.warnings] == ["trace_enabled"]


def test_service_create_refuses_invalid_configuration() -> None:
    service = SimulatorProfileService(FakeStore())  # type: ignore[arg-type]
    with pytest.raises(InvalidRequestError) as excinfo:
        service.create(
            scope=scope(), name="bad", display_name="坏配置", description="",
            spec=make_spec(catalogue_profile_id="verilator", coverage=False,
                           trace_format="none", stages=["simulation", "coverage"]),
            actor=ACTOR, now=NOW,
        )
    assert "coverage_unsupported" in excinfo.value.context["codes"]


def test_service_readiness_reflects_probe_results() -> None:
    spec = make_spec()
    ready = SimulatorProfileService(
        FakeStore(), readiness=lambda: ["verilator"])  # type: ignore[arg-type]
    missing = SimulatorProfileService(
        FakeStore(), readiness=lambda: ["icarus"])  # type: ignore[arg-type]
    assert ready.preview(spec=spec).availability == AVAILABILITY_READY
    assert missing.preview(spec=spec).availability == AVAILABILITY_NOT_READY
    assert missing.preview(spec=spec).valid is True


def test_service_probe_failure_degrades_to_unknown_not_ready() -> None:
    def broken() -> list[str]:
        raise RuntimeError("探测挂了")

    service = SimulatorProfileService(FakeStore(), readiness=broken)  # type: ignore[arg-type]
    report = service.preview(spec=make_spec())
    assert report.availability == AVAILABILITY_UNKNOWN
    assert "simulator_not_installed" not in [item.code for item in report.warnings]


def test_service_marks_missing_local_tool_as_warning() -> None:
    service = SimulatorProfileService(
        FakeStore(), readiness=lambda: ["icarus"])  # type: ignore[arg-type]
    codes = [item.code for item in service.preview(spec=make_spec()).warnings]
    assert "simulator_not_installed" in codes


def test_service_catalogue_marks_availability_and_hdl_choices() -> None:
    service = SimulatorProfileService(
        FakeStore(), readiness=lambda: ["verilator"])  # type: ignore[arg-type]
    entries = {str(item["catalogue_profile_id"]): item for item in service.catalogue()}
    assert set(entries) == {"verilator", "icarus", "questa-experimental",
                            "vcs-experimental", "xcelium-experimental"}
    assert entries["verilator"]["availability"] == AVAILABILITY_READY
    assert entries["icarus"]["availability"] == AVAILABILITY_NOT_READY
    # 商业配方不参与本机判定：说「未知」，不能说「就绪」也不能说「没装」。
    assert entries["questa-experimental"]["availability"] == AVAILABILITY_UNKNOWN
    assert entries["questa-experimental"]["local_runnable"] is False
    assert "vhdl-93" not in entries["verilator"]["hdl_standards"]
    assert hdl_standards_for("vhdl") == ("vhdl-2008", "vhdl-93")
    assert entries["verilator"]["digest"].startswith("sha256:")


def test_service_bindable_version_blocks_disabled_profile_and_default_zero() -> None:
    spec = make_spec()
    record = version_record(spec)
    store = FakeStore(head=head_record(default_version=0))
    store.versions = {1: record}
    service = SimulatorProfileService(store)  # type: ignore[arg-type]
    with pytest.raises(ConflictError, match="默认版本"):
        service.bindable_version(scope=scope(), profile_id="a" * 32)
    store.head = head_record(default_version=1, status=ProfileStatus.DISABLED)
    with pytest.raises(ConflictError, match="停用"):
        service.bindable_version(scope=scope(), profile_id="a" * 32)
    store.head = head_record(default_version=1)
    assert service.bindable_version(scope=scope(), profile_id="a" * 32).version == 1
    store.versions = {1: version_record(spec, status=VersionStatus.RETIRED)}
    with pytest.raises(ConflictError, match="退役"):
        service.bindable_version(scope=scope(), profile_id="a" * 32)


def test_service_default_version_returns_none_when_unset() -> None:
    store = FakeStore(head=head_record(default_version=0))
    service = SimulatorProfileService(store)  # type: ignore[arg-type]
    assert service.default_version(scope=scope(), profile_id="a" * 32) is None
    store.head = head_record(default_version=9, head_version=9)
    with pytest.raises(ConflictError, match="不存在"):
        service.default_version(scope=scope(), profile_id="a" * 32)


def test_service_validate_rereads_stored_version() -> None:
    store = FakeStore(head=head_record(default_version=2))
    store.versions = {2: version_record(make_spec())}
    service = SimulatorProfileService(store)  # type: ignore[arg-type]
    report = service.validate(scope=scope(), profile_id="a" * 32)
    assert report.valid is True
    assert report.simulator == "verilator"
    with pytest.raises(InvalidRequestError):
        service.validate(scope=scope(), profile_id="a" * 32, version=5)


def test_service_archive_keeps_history_and_blocks_reenable() -> None:
    archived = head_record(status=ProfileStatus.ARCHIVED)
    service = SimulatorProfileService(FakeStore(head=archived))  # type: ignore[arg-type]

    def boom(**kwargs: object) -> SimulatorProfileRecord:
        raise AssertionError("归档后不应再写 head")

    service._store.patch = boom  # type: ignore[assignment]
    with pytest.raises(ConflictError, match="归档"):
        service.set_enabled(scope=scope(), profile_id="a" * 32, enabled=True,
                            expected_version=7, actor=ACTOR, now=NOW)


def test_service_uses_workspace_ceiling_not_wider_limits() -> None:
    tighter = ResourceLimits(max_cpus=1, max_memory_mib=512, max_timeout_s=30)
    assert tighter.max_cpus < PROFILE_RESOURCE_CEILING.max_cpus
    service = SimulatorProfileService(FakeStore(), limits=tighter)  # type: ignore[arg-type]
    report = service.preview(spec=make_spec())
    assert report.resources["approved"] == {"cpus": 1, "memory_mib": 512, "timeout_s": 30}
    assert report.valid is True


def test_service_search_passes_cursor_filters_through() -> None:
    store = FakeStore(head=head_record())
    service = SimulatorProfileService(store)  # type: ignore[arg-type]
    items = service.search(scope=scope(), status=ProfileStatus.ACTIVE, limit=10,
                           before_profile_id="z" * 32, before_updated_at=NOW)
    assert len(items) == 1
    assert store.list_calls[0]["status"] is ProfileStatus.ACTIVE
    assert store.list_calls[0]["limit"] == 10
