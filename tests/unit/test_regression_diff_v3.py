"""Regression Diff v3（阶段十三 P1-B）：只比较执行结果。

三层断言：

* 纯函数 ``compare_evidence`` 覆盖 ``docs/design-provenance-and-revision-diff.md``
  §6.2 的五项可比性前置条件与 §6.3 的逐阶段判定；
* ``verdict.overall`` 只由 ``visible``/``hidden`` 决定，形式 PASS 不能盖住仿真失败；
* 路由只读 binding + 归档报告 + 依赖清单，响应里**没有**任何 revision 输入字段。

真实 MySQL / MinIO 的绑定行与字节校验由 ``tests/integration/test_design_diff_mysql.py``
覆盖，这里不伪造存储层语义。
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any, cast

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.api.v3.config import EnterpriseSettings
from app.api.v3.deps import (
    EnterpriseContext,
    Identity,
    get_context,
    get_identity,
)
from app.api.v3.diffs import register_diff_routes
from app.design.binding import RunDesignBinding
from app.errors import ChipDesignError
from app.models.artifacts import ArtifactRef
from app.models.coverage import CoverageMetric
from app.models.design_snapshot import RunConfigOverrides
from app.models.enums import ArtifactKind, ToolStatus
from app.models.regression_diff import (
    REASON_CONFIG_CHANGED,
    REASON_ENVIRONMENT_CHANGED,
    REASON_ENVIRONMENT_UNKNOWN,
    REASON_PACKAGE_CHANGED,
    REASON_PROVENANCE_MISSING,
    REASON_VERIFICATION_CHANGED,
    REASON_VERIFICATION_UNKNOWN,
)
from app.models.workflow_report_v2 import (
    CoverageEvidenceV2,
    FormalEvidenceV2,
    FormalTaskEvidenceV2,
    SimulationEvidenceV2,
    StageResultV2,
    WorkflowOptionsV2,
    WorkflowReportV2,
)
from app.regression.diff import RunEvidence, compare_evidence
from app.security.authorization import (
    AuditEvent,
    AuthorizationService,
    WorkspaceVisibility,
)
from app.security.identity import Principal, PrincipalKind, RoleBinding
from app.security.scope import ResourceScope, Role
from app.storage.artifact_store import ArtifactStore
from app.storage.scoped import ScopedArtifactStore
from app.workflow.v2.dependencies import (
    DependencyManifest,
    EnvironmentIdentity,
    FileFingerprint,
    ToolIdentity,
    VerificationConfiguration,
)

ACTOR = "user:alice"
RUN_A = "a" * 32
RUN_B = "b" * 32
DESIGN_ID = "c" * 32
REVISION_ID = "d" * 32
NOW = datetime(2026, 1, 1, tzinfo=UTC)
RTL_SHA = "sha256:" + "1" * 64
PROFILE_A = "sha256:" + "2" * 64
PROFILE_B = "sha256:" + "3" * 64
SNAPSHOT_A = "sha256:" + "4" * 64
SNAPSHOT_B = "sha256:" + "5" * 64
DESIGN_CONFIG_A = "sha256:" + "6" * 64
DESIGN_CONFIG_B = "sha256:" + "7" * 64
CONFIG_A = "sha256:" + "8" * 64
CONFIG_B = "sha256:" + "9" * 64
VISIBLE_TESTS = 7
HIDDEN_TESTS = 3
REQUIRED_TOOLS = (
    "verilator",
    "cocotb",
    "make",
    "cxx",
    "python_host",
    "python_eda",
    "pydantic",
)


def _workspace() -> ResourceScope:
    return ResourceScope.workspace_scope("acme", "chip", "main", ACTOR)


SCOPE = _workspace()


# --------------------------------------------------------------------------- 证据构造


def _ref(run_id: str, name: str, kind: ArtifactKind) -> ArtifactRef:
    return ArtifactRef(
        run_id=run_id,
        name=name,
        version=1,
        filename="report.json" if kind is not ArtifactKind.RTL else "fifo.sv",
        checksum=RTL_SHA,
        size_bytes=16,
        media_type="application/json" if kind is not ArtifactKind.RTL else "text/x-systemverilog",
        kind=kind,
    )


def _sim(run_id: str, *, tests: int, failures: int, exit_code: int) -> SimulationEvidenceV2:
    return SimulationEvidenceV2(
        results_xml=_ref(run_id, "results", ArtifactKind.RESULTS_XML),
        execution=_ref(run_id, "execution", ArtifactKind.REPORT),
        tests=tests,
        failures=failures,
        skipped=0,
        expected_tests=tests,
        exit_code=exit_code,
        timed_out=False,
    )


def _sim_stage(name: str, status: str, run_id: str) -> StageResultV2:
    if status not in {"PASSED", "FAILED"}:
        # 未执行/工具缺失：阶段不带仿真证据，避免伪造计数。
        return StageResultV2(stage=cast(Any, name), status=cast(Any, status))
    expected = VISIBLE_TESTS if name == "visible" else HIDDEN_TESTS
    passed = status == "PASSED"
    return StageResultV2(
        stage=cast(Any, name),
        status=cast(Any, status),
        rtl_checksum=RTL_SHA,
        simulation=_sim(
            run_id,
            tests=expected,
            failures=0 if passed else 2,
            exit_code=0 if passed else 1,
        ),
    )


def _coverage_stage(run_id: str, *, hit: int, total: int) -> StageResultV2:
    """schema 2 覆盖证据：指标只来自工具报告，不进交付门禁。"""
    return StageResultV2(
        stage="coverage",
        status="PASSED",
        rtl_checksum=RTL_SHA,
        artifacts=(_ref(run_id, "coverage_report", ArtifactKind.REPORT),),
        eda=CoverageEvidenceV2(
            results_xml=_ref(run_id, "coverage_results", ArtifactKind.RESULTS_XML),
            execution=_ref(run_id, "coverage_execution", ArtifactKind.REPORT),
            line=CoverageMetric(hit=hit, total=total),
            toggle=CoverageMetric(hit=hit, total=total),
            tests=VISIBLE_TESTS,
            failures=0,
            skipped=0,
            expected_tests=VISIBLE_TESTS,
            exit_code=0,
            timed_out=False,
        ),
    )


def _formal_stage(run_id: str, *, status: str) -> StageResultV2:
    """形式证据与仿真彻底分开：``simulation_pass`` 恒 False。"""
    task = FormalTaskEvidenceV2(
        task="fifo_bmc",
        mode="bmc",
        depth=24,
        tool_status=ToolStatus.OK if status == "PASSED" else ToolStatus.NOT_INSTALLED,
        status="PASS" if status == "PASSED" else None,
        rtl=_ref(run_id, "fifo", ArtifactKind.RTL),
        report=_ref(run_id, "formal_report", ArtifactKind.REPORT),
    )
    return StageResultV2(
        stage="formal",
        status=cast(Any, status),
        rtl_checksum=RTL_SHA,
        formal_tasks=(task.task,),
        artifacts=(task.report,) if status == "PASSED" else (),
        eda=FormalEvidenceV2(isolation="none", tasks=(task,)),
    )


def _report(
    run_id: str,
    *,
    visible: str | None = "PASSED",
    hidden: str | None = "PASSED",
    coverage: tuple[int, int] | None = None,
    formal: str | None = None,
    package: str = "legacy",
    dependency_manifest: ArtifactRef | None = None,
) -> WorkflowReportV2:
    stages: list[StageResultV2] = []
    if visible is not None:
        stages.append(_sim_stage("visible", visible, run_id))
    if hidden is not None:
        stages.append(_sim_stage("hidden", hidden, run_id))
    if coverage is not None:
        stages.append(_coverage_stage(run_id, hit=coverage[0], total=coverage[1]))
    if formal is not None:
        stages.append(_formal_stage(run_id, status=formal))
    return WorkflowReportV2(
        run_id=run_id,
        design="fifo",
        # 夹具只造仿真/工具证据，不声称整次 run 交付成功（spec/design/lint 不在本夹具内）。
        status="FAILED" if "FAILED" in {visible, hidden} else "BLOCKED",
        verification_package=cast(Any, package),
        options=WorkflowOptionsV2(),
        request=_ref(run_id, "fifo_v2_request", ArtifactKind.REPORT),
        rtl=_ref(run_id, "fifo", ArtifactKind.RTL),
        dependency_manifest=dependency_manifest,
        stages=tuple(stages),
    )


def _binding(
    run_id: str,
    *,
    snapshot: str = SNAPSHOT_A,
    design_config: str = DESIGN_CONFIG_A,
    config: str = CONFIG_A,
) -> RunDesignBinding:
    return RunDesignBinding(
        run_id=run_id,
        scope=SCOPE,
        design_id=DESIGN_ID,
        design_revision_id=REVISION_ID,
        snapshot_hash=snapshot,
        design_config_hash=design_config,
        manifest_ref=_ref(f"design-{DESIGN_ID}", "manifest", ArtifactKind.REPORT),
        entry_file="rtl/fifo.sv",
        top_module="fifo",
        inputs=(),
        run_overrides=RunConfigOverrides(),
        config_hash=config,
        binding_checksum=RTL_SHA,
        created_by=ACTOR,
        created_at=NOW,
    )


def _dependency(
    *,
    profile: str = PROFILE_A,
    tool_version: str = "verilator 5.036",
    complete: bool = True,
) -> DependencyManifest:
    """一份真实形状的依赖清单；``complete=False`` 表示环境未知。"""

    files = (
        {"path": "Makefile", "role": "recipe"},
        {"path": "spec/fifo.json", "role": "specification"},
        {"path": "tests/hidden/test_hidden.py", "role": "hidden_test"},
        {"path": "tests/visible/test_visible.py", "role": "visible_test"},
        {"path": "verification/reference.py", "role": "reference_model"},
    )
    environment = (
        EnvironmentIdentity(
            isolation="none",
            platform="linux-x86_64",
            tools=tuple(
                ToolIdentity(
                    name=name,
                    version_output=tool_version if name == "verilator" else f"{name} 1.0",
                )
                for name in REQUIRED_TOOLS
            ),
            python_packages_checksum=RTL_SHA,
            evidence=_ref("environment", "environment", ArtifactKind.ENVIRONMENT),
        )
        if complete
        else EnvironmentIdentity()
    )
    return DependencyManifest(
        design="fifo",
        profile_checksum=profile,
        specification=_ref("fixture", "specification", ArtifactKind.SPEC),
        specification_digest=RTL_SHA,
        rtl=_ref("fixture", "rtl", ArtifactKind.RTL),
        files=tuple(
            FileFingerprint(path=item["path"], role=cast(Any, item["role"]), checksum=RTL_SHA, size_bytes=8)
            for item in sorted(files, key=lambda entry: entry["path"])
        ),
        configuration=VerificationConfiguration(
            seed=1,
            timeout_s=600.0,
            trace_format="none",
            coverage=False,
            assertions=False,
            visible_tests=VISIBLE_TESTS,
            hidden_tests=HIDDEN_TESTS,
        ),
        environment=environment,
    )


def _evidence(
    run_id: str,
    report: WorkflowReportV2,
    *,
    binding: RunDesignBinding | None = None,
    dependency: DependencyManifest | None = None,
    attempt: int = 1,
) -> RunEvidence:
    return RunEvidence(
        run_id=run_id,
        attempt=attempt,
        report=report,
        binding=_binding(run_id) if binding is None else binding,
        dependency=_dependency() if dependency is None else dependency,
    )


def _change(payload: Any, stage: str) -> str:
    for item in payload["stages"]:
        if item["stage"] == stage:
            return item["change"]
    raise AssertionError(f"响应缺少阶段 {stage}")


# --------------------------------------------------------------------------- 纯函数：可比性


def test_identical_runs_are_comparable_and_digest_is_stable() -> None:
    diff = compare_evidence(_evidence(RUN_A, _report(RUN_A)), _evidence(RUN_B, _report(RUN_B)))
    assert diff.comparable is True and diff.reasons == ()
    assert diff.design_changed is False and diff.same_snapshot is True
    assert diff.a.provenance_status == "valid" and diff.a.verification_digest is not None
    assert {item.stage for item in diff.stages} == {"visible", "hidden"}
    assert all(item.change == "unchanged" for item in diff.stages)
    assert diff.verdict.simulation == "unchanged" and diff.verdict.overall == "unchanged"
    # 同一对证据两次比较必须给出同一摘要。
    again = compare_evidence(_evidence(RUN_A, _report(RUN_A)), _evidence(RUN_B, _report(RUN_B)))
    assert again.diff_digest == diff.diff_digest and diff.diff_digest.startswith("sha256:")


def test_visible_regression_sets_overall_regressed() -> None:
    diff = compare_evidence(
        _evidence(RUN_A, _report(RUN_A)),
        _evidence(RUN_B, _report(RUN_B, visible="FAILED")),
    )
    assert diff.comparable is True
    assert _change(diff.model_dump(mode="json"), "visible") == "regressed"
    assert diff.verdict.simulation == "regressed" and diff.verdict.overall == "regressed"
    visible = next(item for item in diff.stages if item.stage == "visible")
    assert visible.a is not None and visible.b is not None
    assert (visible.a.tests, visible.a.failures) == (VISIBLE_TESTS, 0)
    assert (visible.b.failures, visible.b.exit_code) == (2, 1)


def test_failed_to_passed_is_improved() -> None:
    diff = compare_evidence(
        _evidence(RUN_A, _report(RUN_A, visible="FAILED")),
        _evidence(RUN_B, _report(RUN_B)),
    )
    assert diff.verdict.simulation == "improved" and diff.verdict.overall == "improved"


def test_missing_stage_is_missing_not_regressed() -> None:
    diff = compare_evidence(
        _evidence(RUN_A, _report(RUN_A)),
        _evidence(RUN_B, _report(RUN_B, hidden=None)),
    )
    hidden = next(item for item in diff.stages if item.stage == "hidden")
    assert hidden.change == "missing" and hidden.b is None
    # 阶段缺失只标 missing：没跑过的阶段不能算退化。
    assert diff.verdict.overall == "unchanged"


def test_tool_not_installed_is_inconclusive() -> None:
    diff = compare_evidence(
        _evidence(RUN_A, _report(RUN_A, visible="NOT_INSTALLED")),
        _evidence(RUN_B, _report(RUN_B)),
    )
    assert _change(diff.model_dump(mode="json"), "visible") == "inconclusive"
    assert diff.verdict.overall == "inconclusive"


def test_stage_order_follows_registered_order() -> None:
    diff = compare_evidence(
        _evidence(RUN_A, _report(RUN_A, hidden=None, coverage=(10, 10))),
        _evidence(RUN_B, _report(RUN_B, hidden=None, coverage=(10, 10))),
    )
    assert [item.stage for item in diff.stages] == ["visible", "coverage"]


def test_missing_binding_is_legacy_and_incomparable() -> None:
    # 历史 run：有归档报告与依赖清单，但没有 binding，不能推断 revision。
    legacy = RunEvidence(run_id=RUN_B, attempt=1, report=_report(RUN_B), dependency=_dependency())
    diff = compare_evidence(_evidence(RUN_A, _report(RUN_A)), legacy)
    assert diff.comparable is False and diff.reasons == (REASON_PROVENANCE_MISSING,)
    assert diff.b.provenance_status == "legacy" and diff.b.snapshot_hash is None
    assert diff.b.config_hash is None and diff.b.verification_digest is not None
    assert diff.same_snapshot is False and diff.design_changed is False
    assert diff.verdict.overall == "inconclusive"


def test_config_hash_change_blocks_comparison() -> None:
    diff = compare_evidence(
        _evidence(RUN_A, _report(RUN_A)),
        _evidence(RUN_B, _report(RUN_B), binding=_binding(RUN_B, config=CONFIG_B)),
    )
    assert diff.comparable is False and diff.reasons == (REASON_CONFIG_CHANGED,)
    # 同 revision 换 run 级配置：输入没变，但两次结果不能直接比。
    assert diff.same_snapshot is True and diff.design_changed is False


def test_verification_digest_change_blocks_comparison() -> None:
    diff = compare_evidence(
        _evidence(RUN_A, _report(RUN_A)),
        _evidence(RUN_B, _report(RUN_B), dependency=_dependency(profile=PROFILE_B)),
    )
    assert diff.comparable is False
    assert diff.reasons == (REASON_VERIFICATION_CHANGED,)


def test_environment_change_is_named_separately() -> None:
    diff = compare_evidence(
        _evidence(RUN_A, _report(RUN_A)),
        _evidence(RUN_B, _report(RUN_B), dependency=_dependency(tool_version="verilator 5.040")),
    )
    assert diff.comparable is False
    # 聚合指纹先变，环境维度再单独指认；顺序固定。
    assert diff.reasons == (REASON_VERIFICATION_CHANGED, REASON_ENVIRONMENT_CHANGED)


def test_missing_dependency_manifest_is_unknown() -> None:
    # 归档报告可能没有依赖清单：资产与环境都不可知，不能给可比结论。
    left = RunEvidence(run_id=RUN_A, attempt=1, report=_report(RUN_A), binding=_binding(RUN_A))
    right = RunEvidence(run_id=RUN_B, attempt=1, report=_report(RUN_B), binding=_binding(RUN_B))
    diff = compare_evidence(left, right)
    assert diff.comparable is False
    assert diff.reasons == (REASON_VERIFICATION_UNKNOWN, REASON_ENVIRONMENT_UNKNOWN)


def test_unknown_environment_blocks_comparison() -> None:
    unknown = _dependency(complete=False)
    diff = compare_evidence(
        _evidence(RUN_A, _report(RUN_A), dependency=unknown),
        _evidence(RUN_B, _report(RUN_B), dependency=unknown),
    )
    assert diff.comparable is False and diff.reasons == (REASON_ENVIRONMENT_UNKNOWN,)
    assert diff.a.environment_complete is False


def test_package_change_blocks_comparison() -> None:
    # 验证包换了，仿真预期计数与 suite 身份都不同：旧报告不能当新包基线。
    diff = compare_evidence(
        _evidence(RUN_A, _report(RUN_A)),
        _evidence(RUN_B, _report(RUN_B, visible=None, hidden=None, package="enhanced-v1")),
    )
    assert diff.comparable is False and diff.reasons == (REASON_PACKAGE_CHANGED,)
    assert diff.verdict.overall == "inconclusive"


# --------------------------------------------------------------------------- 纯函数：逐指标


def test_coverage_metric_change_is_listed_without_verdict_change() -> None:
    diff = compare_evidence(
        _evidence(RUN_A, _report(RUN_A, coverage=(10, 10))),
        _evidence(RUN_B, _report(RUN_B, coverage=(8, 10))),
    )
    coverage = next(item for item in diff.stages if item.stage == "coverage")
    assert coverage.change == "unchanged"
    assert coverage.a is not None and coverage.a.line_percent == 100.0
    assert coverage.b is not None and coverage.b.line_percent == 80.0
    assert diff.verdict.overall == "unchanged"


def test_formal_pass_does_not_mask_simulation_regression() -> None:
    diff = compare_evidence(
        _evidence(RUN_A, _report(RUN_A, formal="NOT_INSTALLED")),
        _evidence(RUN_B, _report(RUN_B, visible="FAILED", formal="PASSED")),
    )
    formal = next(item for item in diff.stages if item.stage == "formal")
    assert formal.change == "inconclusive"
    assert formal.b is not None
    assert (formal.b.formal_tasks_passed, formal.b.formal_tasks_total) == (1, 1)
    assert (formal.b.formal_mode, formal.b.formal_depth) == ("bmc", 24)
    # 形式 PASS 不替代仿真 PASS：整体仍按真实 results.xml 判退化。
    assert diff.verdict.simulation == "regressed" and diff.verdict.overall == "regressed"
    assert "形式" in diff.verdict.note


# --------------------------------------------------------------------------- 路由


class _Bindings:
    def __init__(self, bindings: dict[str, RunDesignBinding]) -> None:
        self._bindings = bindings
        self.reads: list[str] = []

    def get(self, *, run_id: str, scope: ResourceScope) -> RunDesignBinding | None:
        self.reads.append(run_id)
        record = self._bindings.get(run_id)
        return record if record is not None and record.scope.scope_key == scope.scope_key else None


class _Directory:
    def __init__(self, bindings: dict[str, tuple[RoleBinding, ...]]) -> None:
        self._bindings = bindings
        self.events: list[AuditEvent] = []

    def bindings_for(self, subject: str) -> tuple[RoleBinding, ...]:
        return tuple(self._bindings.get(subject, ()))

    def workspace_visibility(self, scope: ResourceScope) -> WorkspaceVisibility | None:
        return WorkspaceVisibility.PRIVATE

    def scope_exists(self, scope: ResourceScope) -> bool:
        return True

    def record_audit(self, event: AuditEvent) -> None:
        self.events.append(event)


class _Spaces:
    def __init__(self, scope: ResourceScope) -> None:
        self.scope = scope

    def resolve_workspace(self, tenant: str, project: str, workspace: str) -> ResourceScope:
        return self.scope


@contextmanager
def _client(
    tmp_path: Any, *, role: Role | None = Role.DEVELOPER
) -> Iterator[tuple[TestClient, ArtifactStore, _Bindings]]:
    artifacts = ArtifactStore(tmp_path / "artifacts")
    bindings = _Bindings({})
    app = FastAPI()
    register_diff_routes(
        app,
        store=cast(Any, SimpleNamespace(get=lambda **_: None)),
        service=cast(Any, SimpleNamespace(read_revision=lambda **_: None)),
        bindings=cast(Any, bindings),
    )

    binding = None if role is None else RoleBinding(scope=SCOPE, role=role)
    directory = _Directory({} if binding is None else {ACTOR: (binding,)})
    principal = Principal(
        subject=ACTOR,
        kind=PrincipalKind.USER,
        issuer="https://idp",
        bindings=() if binding is None else (binding,),
    )
    context = EnterpriseContext(
        settings=EnterpriseSettings(),
        database=cast(Any, None),
        directory=cast(Any, directory),
        spaces=cast(Any, _Spaces(SCOPE)),
        sessions=cast(Any, None),
        authz=AuthorizationService(directory),
        tokens=cast(Any, None),
        artifacts=cast(Any, artifacts),
        legacy=cast(Any, None),
        oidc=None,
        local_tokens=cast(Any, None),
    )

    @app.exception_handler(ChipDesignError)
    async def _on_error(_: Any, exc: ChipDesignError) -> JSONResponse:
        return JSONResponse(status_code=exc.http_status, content=exc.public_dict())

    app.dependency_overrides[get_context] = lambda: context
    app.dependency_overrides[get_identity] = lambda: Identity(principal=principal, via="session")
    with TestClient(app) as client:
        yield client, artifacts, bindings


BASE = "/api/v3/workspaces/acme/chip/main/regression/diff"


def _seed(
    artifacts: ArtifactStore,
    base_run_id: str,
    *,
    report_factory: Any,
    dependency: DependencyManifest | None,
    attempt: int = 1,
) -> None:
    """按归档布局播种：依赖清单先落，再把它的引用写进报告。

    归档报告的 ``run_id`` 是**命名空间** id（``scoped_run_id``），不是 base run id；
    ``load_report`` 会校验两者一致。
    """

    scoped = ScopedArtifactStore(
        artifacts, scope=SCOPE, base_run_id=base_run_id, attempt=attempt
    )
    dependency_ref = None
    if dependency is not None:
        dependency_ref = scoped.put_json(
            name="fifo_v2_dependencies", payload=dependency.model_dump(mode="json")
        ).inner
    report = report_factory(scoped.run_id)
    body = report.model_copy(update={"dependency_manifest": dependency_ref})
    scoped.put_json(name="fifo_v2_report", payload=body.model_dump(mode="json"))


def test_endpoint_reports_comparable_pair_without_design_inputs(tmp_path: Any) -> None:
    with _client(tmp_path) as (client, artifacts, bindings):
        _seed(artifacts, RUN_A, report_factory=_report, dependency=_dependency())
        _seed(artifacts, RUN_B, report_factory=_report, dependency=_dependency())
        bindings._bindings.update({RUN_A: _binding(RUN_A), RUN_B: _binding(RUN_B)})

        response = client.get(f"{BASE}?base={RUN_A}&compare={RUN_B}")
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["comparable"] is True and payload["reasons"] == []
        assert payload["verdict"]["overall"] == "unchanged"
        assert payload["a"]["verification_digest"] == payload["b"]["verification_digest"]
        # 结果比较不携带任何设计输入字段：两个端点互不复用数据。
        assert "files" not in payload and "structure" not in payload
        assert "identical" not in payload
        assert client.get(f"{BASE}?base={RUN_A}&compare={RUN_B}").json()["diff_digest"] == payload["diff_digest"]


def test_endpoint_without_binding_reports_legacy(tmp_path: Any) -> None:
    with _client(tmp_path) as (client, artifacts, _):
        _seed(artifacts, RUN_A, report_factory=_report, dependency=_dependency())
        _seed(artifacts, RUN_B, report_factory=_report, dependency=_dependency())

        payload = client.get(f"{BASE}?base={RUN_A}&compare={RUN_B}").json()
        assert payload["comparable"] is False
        assert payload["reasons"] == [REASON_PROVENANCE_MISSING]
        assert payload["a"]["provenance_status"] == "legacy"
        assert payload["verdict"]["overall"] == "inconclusive"


def test_endpoint_requires_archived_report_in_the_requested_attempt(tmp_path: Any) -> None:
    with _client(tmp_path) as (client, artifacts, bindings):
        _seed(artifacts, RUN_A, report_factory=_report, dependency=None, attempt=2)
        _seed(artifacts, RUN_B, report_factory=_report, dependency=None, attempt=2)
        bindings._bindings.update({RUN_A: _binding(RUN_A), RUN_B: _binding(RUN_B)})

        missing = client.get(f"{BASE}?base={RUN_A}&compare={RUN_B}")
        assert missing.status_code == 404
        assert missing.json()["code"] == "RESOURCE_NOT_FOUND"

        found = client.get(f"{BASE}?base={RUN_A}&compare={RUN_B}&attempt_base=2&attempt_compare=2")
        assert found.status_code == 200, found.text
        assert found.json()["a"]["attempt"] == 2


def test_endpoint_rejects_invalid_run_id(tmp_path: Any) -> None:
    with _client(tmp_path) as (client, _, bindings):
        response = client.get(f"{BASE}?base=not-a-run&compare={RUN_B}")
        assert response.status_code == 422
        assert response.json()["code"] == "INVALID_REQUEST"
        # 非法标识在进入存储层之前就被拒。
        assert bindings.reads == []


def test_endpoint_denies_reader_without_role(tmp_path: Any) -> None:
    with _client(tmp_path, role=None) as (client, artifacts, bindings):
        _seed(artifacts, RUN_A, report_factory=_report, dependency=None)
        response = client.get(f"{BASE}?base={RUN_A}&compare={RUN_B}")
        assert response.status_code == 403
        assert response.json()["code"] == "ACCESS_DENIED"
        assert bindings.reads == []
