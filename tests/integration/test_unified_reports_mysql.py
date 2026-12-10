"""P6 报告只读侧的真库集成：分页与过滤落在真实 MySQL，子资源读真实 MinIO 字节。

单测层（``tests/unit/test_unified_reports.py``）用假存储盯拒绝语义；这一层盯的是
``list_reports`` 的 SQL 是否真的在库里过滤、keyset 翻页会不会漏行或重复，以及
:class:`RunManifestStore` 能否把桶里的字节按登记摘要复验回来。所有数字仍只来自
仓库里真实产出的 ``results.xml`` 与 Verilator ``fifo_dump.vcd`` 夹具（红线 1、8）。
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

from app.design.ledger import RevisionLedgerStore
from app.design.ledger_service import RevisionLedgerService
from app.design.models import DesignDraftBody, DesignRecord
from app.errors import ArtifactIntegrityError, InvalidRequestError, ResourceNotFoundError
from app.models.artifacts import ArtifactRef
from app.models.design_snapshot import ToolchainProfile
from app.models.enums import ArtifactKind, Verdict
from app.scheduling.models import JobOutcome
from app.security.scope import ResourceScope
from app.storage.artifact_store import sha256_of
from app.storage.unified_artifacts import (
    MANIFEST_FILENAME,
    MANIFEST_NAME,
    AttemptNamespace,
    RunManifestObject,
    StagedArtifact,
    UnifiedArtifactBytes,
)
from app.tools.eda.job_advanced import ARTIFACTS as ADVANCED_ARTIFACTS
from app.tools.eda.job_simulation import WAVEFORM_FILENAME, WAVEFORM_NAME
from app.tools.eda.results_xml import parse_results_xml
from app.tools.eda.vcd_index import index_waveform
from app.tools.eda.yosys import verify_synthesis_outputs
from app.workflow.unified.evidence import (
    ADVANCED_PORTS,
    AdvancedEvidence,
    LintEvidence,
    PublishedOutput,
    SimulationEvidence,
    StagePublication,
)
from app.workflow.unified.manifest import RunManifestStore
from app.workflow.unified.models import (
    LaunchSpec,
    LogicalRun,
    RunState,
    StageKind,
    StageSpec,
    StageState,
    Workflow,
)
from app.workflow.unified.profiles import DEFAULT_RESOURCES
from app.workflow.unified.reports import UnifiedReportService
from app.workflow.unified.runs import LogicalRunStore, ReportPage, ReportQuery, RunService
from tests.support.unified_mysql import UnifiedMySQLFixture, isolated_unified_storage
from tests.unit.test_unified_reports import (
    FORMAL_INVENTORY,
    FORMAL_LOG,
    FORMAL_STATUS,
    SYNTH_LOG,
    SYNTH_NETLIST,
    SYNTH_STAT,
    SYNTH_VERILOG,
)

pytestmark = pytest.mark.storage_docker

ACTOR = "user:it-reports"
BASE = datetime(2026, 11, 20, 8, 0, 0, tzinfo=UTC)
FIXTURES = Path(__file__).parents[1] / "fixtures"
RESULTS_XML = (FIXTURES / "coverage/verilator-5.050/visible/results.xml").read_bytes()
NATIVE = parse_results_xml(FIXTURES / "coverage/verilator-5.050/visible/results.xml")
WAVEFORM_VCD = (FIXTURES / "vcd/verilator-5.050/fifo_dump.vcd").read_bytes()
COVERAGE_DAT = b"TN:,fifo\nSF:rtl/fifo.sv\nDA:1,1\nend_of_record\n"
ENTRY_TEXT = "module fifo(input clk); endmodule\n"


@pytest.fixture(scope="module")
def storage(tmp_path_factory: pytest.TempPathFactory) -> Iterator[UnifiedMySQLFixture]:
    """容器按模块复用：每个用例各自的 scope_key 已保证互不干扰。

    逐用例重启 mysql:8.4 只会把「等容器就绪」变成随机基础设施故障。
    """

    root = tmp_path_factory.mktemp("unified-reports")
    with isolated_unified_storage(root, ready_ledger=True) as opened:
        yield opened


def _now() -> datetime:
    return datetime.now(UTC)


def _scope() -> ResourceScope:
    return ResourceScope.workspace_scope("it-reports", "chip", f"w-{uuid4().hex[:12]}", ACTOR)


def _body(design_id: str) -> DesignDraftBody:
    return DesignDraftBody.model_validate({
        "schema": 3, "design_id": design_id, "top_module": "fifo", "entry_file": "rtl/fifo.sv",
        "files": [{"path": "rtl/fifo.sv", "text": ENTRY_TEXT}], "include_dirs": ["."],
        "parameters": {"DATA_WIDTH": 8, "DEPTH": 16},
        "design_configuration": {"verification_package": "legacy"},
    })


def _design(design_id: str, scope: ResourceScope) -> DesignRecord:
    now = _now()
    return DesignRecord(
        design_id=design_id, scope=scope, design_key=f"fifo-{uuid4().hex[:8]}", source="user",
        status="active", display_name="FIFO", top_module="fifo", head_revision_id=None,
        head_seq=0, draft_version=0, draft_checksum=None, created_by=ACTOR, created_at=now,
        updated_at=now,
    )


def _spec() -> LaunchSpec:
    return LaunchSpec(
        runtime_profile="managed-simulation", runtime_profile_version=2,
        approved_toolchain=ToolchainProfile(), top_module="fifo",
        requested_resources=DEFAULT_RESOURCES, approved_resources=DEFAULT_RESOURCES,
    )


@dataclass(frozen=True)
class GenerationPlan:
    """一个已发布代次：清单声明的 Run 状态 + 该代次的阶段条目。"""

    generation: int
    state: RunState
    entries: tuple[tuple[str, StageState, str | None, StagePublication | None], ...]


@dataclass(frozen=True)
class Indexed:
    """报告索引应当返回的一行；由测试独立记账，用来交叉核对 SQL 排序。"""

    run_id: str
    created_at: datetime
    state: str
    design_id: str
    workflow_id: str


@dataclass(frozen=True)
class Seeded:
    published: tuple[Indexed, ...]
    hidden: tuple[str, ...]
    tied: tuple[str, str]
    legacy_run_id: str


class Harness:
    """真 MySQL + 真 MinIO 上的报告读口装配。写入全部走生产模型，不造 sidecar。"""

    def __init__(self, opened: UnifiedMySQLFixture) -> None:
        self.scope = _scope()
        self.opened = opened
        self.objects = UnifiedArtifactBytes(opened.artifacts)
        self.manifests = RunManifestStore(opened.database, objects=self.objects)
        self.runs = LogicalRunStore(opened.database)
        ledger = RevisionLedgerStore(opened.database)
        designs = RevisionLedgerService(ledger, opened.artifacts)
        self.run_service = RunService(designs, self.runs)
        self.service = UnifiedReportService(runs=self.runs, manifests=self.manifests)
        # 测试自己记账的期望索引，用来独立核对 SQL 的排序与翻页。
        self.published_rows: dict[str, Indexed] = {}
        self.revisions: dict[str, tuple[str, str]] = {}
        for alias in ("a", "b"):
            design_id = uuid4().hex
            ledger.create(_design(design_id, self.scope), draft=_body(design_id))
            designs.commit(
                scope=self.scope, design=ledger.get(scope=self.scope, design_id=design_id),
                body=_body(design_id), expected_draft_version=0, actor=ACTOR, now=_now(), message="init",
            )
            head = ledger.get(scope=self.scope, design_id=design_id)
            assert head is not None and head.head_revision_id is not None
            self.revisions[alias] = (design_id, str(head.head_revision_id))

    # --------------------------------------------------------------- 写侧脚手架

    def submit(self, alias: str, workflow_id: str, key: str) -> LogicalRun:
        design_id, revision_id = self.revisions[alias]
        workflow = Workflow(
            workflow_id=workflow_id, version=1,
            stages=(StageSpec(stage_id="simulation", kind=StageKind.SIMULATION),),
        )
        return self.run_service.submit(
            scope=self.scope, actor=ACTOR, design_id=design_id, design_revision_id=revision_id,
            workflow=workflow, spec=_spec(), idempotency_key=key,
        ).run

    def _attempt(self, run_id: str) -> AttemptNamespace:
        return AttemptNamespace(
            scope=self.scope, run_id=run_id, job_id=uuid4().hex, attempt_id=uuid4().hex, fence=1,
        )

    def _staged(self, attempt: AttemptNamespace, name: str, filename: str, kind: ArtifactKind,
                data: bytes) -> StagedArtifact:
        return self.objects.stage(attempt=attempt, name=name, filename=filename, kind=kind, data=data)

    def _chore(self, attempt: AttemptNamespace) -> tuple[StagedArtifact, StagedArtifact, StagedArtifact]:
        return (
            self._staged(attempt, "tool_execution", "tool_execution.json", ArtifactKind.REPORT, b'{"calls":[]}'),
            self._staged(attempt, "input_receipt", "input_receipt.json", ArtifactKind.REPORT, b"{}"),
            self._staged(attempt, "tool_trace", "tool_trace.json", ArtifactKind.REPORT, b'{"calls":[]}'),
        )

    def _simulation(self, run: LogicalRun, *, with_waveform: bool = False) -> StagePublication:
        attempt = self._attempt(run.run_id)
        result = self._staged(attempt, "results", "results.xml", ArtifactKind.RESULTS_XML, RESULTS_XML)
        execution, receipt, trace = self._chore(attempt)
        coverage = self._staged(attempt, "coverage", "coverage.dat", ArtifactKind.REPORT, COVERAGE_DAT)
        outputs = [PublishedOutput(artifact_type="cocotb-results", ref=result),
                   PublishedOutput(artifact_type="coverage-dat", ref=coverage)]
        waveform = None
        if with_waveform:
            waveform = self._staged(attempt, WAVEFORM_NAME, WAVEFORM_FILENAME, ArtifactKind.WAVEFORM,
                                    WAVEFORM_VCD)
        return StagePublication(
            attempt=attempt, session_id=uuid4().hex, snapshot_hash=run.snapshot_hash, stage_id="simulation",
            container_execution_id=uuid4().hex, outcome=JobOutcome.PASSED, inputs={}, outputs=tuple(outputs),
            simulation=SimulationEvidence(
                expected_tests=NATIVE.tests, counts=NATIVE, result=result, tool_execution=execution,
                input_receipt=receipt, tool_trace=trace, waveform=waveform,
            ),
        )

    def _lint(self, run: LogicalRun) -> StagePublication:
        attempt = self._attempt(run.run_id)
        log = self._staged(attempt, "lint_log", "lint.log", ArtifactKind.LOG, b"Warning:- 2\n")
        execution, receipt, trace = self._chore(attempt)
        return StagePublication(
            attempt=attempt, session_id=uuid4().hex, snapshot_hash=run.snapshot_hash, stage_id="lint",
            container_execution_id=uuid4().hex, outcome=JobOutcome.PASSED, inputs={}, outputs=(),
            lint=LintEvidence(exit_code=0, errors=0, warnings=2, result=log, tool_execution=execution,
                              input_receipt=receipt, tool_trace=trace),
        )

    def _advanced(self, run: LogicalRun, kind: StageKind, payload: dict[str, bytes],
                  metrics: dict[str, Any]) -> StagePublication:
        attempt = self._attempt(run.run_id)
        spec = ADVANCED_ARTIFACTS[kind.value]
        refs = {
            name: self._staged(attempt, name, filename, artifact_kind, raw)
            for name, filename, artifact_kind, _ in spec for raw in (payload[name],)
        }
        execution, receipt, trace = self._chore(attempt)
        result = refs[spec[0][0]]
        attachments = tuple(refs[name] for name, _, _, _ in spec[1:])
        port, artifact_type = ADVANCED_PORTS[kind]
        return StagePublication(
            attempt=attempt, session_id=uuid4().hex, snapshot_hash=run.snapshot_hash, stage_id=kind.value,
            container_execution_id=uuid4().hex, outcome=JobOutcome.PASSED, inputs={},
            outputs=(PublishedOutput(artifact_type=artifact_type, ref=refs[port]),),
            advanced=AdvancedEvidence(
                kind=kind, verdict=Verdict.PASS, result=result, attachments=attachments,
                tool_execution=execution, input_receipt=receipt, tool_trace=trace, metrics=metrics,
            ),
        )

    def _manifest_bytes(self, run: LogicalRun, plan: GenerationPlan) -> bytes:
        value = {
            "schema_version": 2, "generation": plan.generation,
            "run": run.model_dump(mode="json", exclude={"manifest", "finished_at", "generation", "state"}),
            "state": plan.state.value,
            "stages": [
                {"stage_id": stage_id, "state": state.value, "reason": reason, "job": None,
                 "publication": None if publication is None else publication.model_dump(mode="json")}
                for stage_id, state, reason, publication in plan.entries
            ],
        }
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")

    def publish(self, run: LogicalRun, *, state: RunState, created_at: datetime,
                generations: tuple[GenerationPlan, ...], ledger: bool = True) -> ArtifactRef:
        """按生产 ``finalize`` 的同一形状落库：字节入桶、账本行、Run 权威指针。"""
        refs: dict[int, ArtifactRef] = {}
        for plan in generations:
            data = self._manifest_bytes(run, plan)
            ref = ArtifactRef(
                run_id=run.run_id, name=MANIFEST_NAME, version=plan.generation, filename=MANIFEST_FILENAME,
                kind=ArtifactKind.REPORT, media_type="application/json", checksum=sha256_of(data),
                size_bytes=len(data), created_at=run.created_at,
            )
            self.objects.stage_manifest(RunManifestObject(scope=self.scope, ref=ref), data)
            refs[plan.generation] = ref
            if not ledger:
                continue
            with self.opened.database.transaction() as conn:
                self.opened.database.execute(
                    conn, "INSERT INTO platform_unified_run_manifests "
                          "(run_id,generation,scope_key,state,ref_json,published_at) VALUES (%s,%s,%s,%s,%s,%s)",
                    (run.run_id, plan.generation, self.scope.scope_key, plan.state.value, ref.model_dump_json(),
                     (created_at + timedelta(seconds=1 + plan.generation)).replace(tzinfo=None)),
                )
        head = refs[max(refs)]
        self._update(run.run_id, state=state.value, manifest_ref_json=head.model_dump_json(),
                    generation=max(refs), created_at=created_at, finished_at=created_at + timedelta(seconds=30))
        return head

    def _update(self, run_id: str, **columns: object) -> None:
        names = ", ".join(f"{column}=%s" for column in columns)
        values = [
            value.replace(tzinfo=None) if isinstance(value, datetime) else value
            for value in columns.values()
        ]
        with self.opened.database.transaction() as conn:
            self.opened.database.execute(
                conn, f"UPDATE platform_unified_runs SET {names} WHERE run_id=%s AND scope_key=%s",
                (*values, run_id, self.scope.scope_key),
            )

    # --------------------------------------------------------------- 索引脚手架

    def page(self, **request: Any) -> ReportPage:
        return self.service.page(scope=self.scope, request=ReportQuery(**request))

    def ids(self, **request: Any) -> set[str]:
        """一次调用拿到的 Run 主键集合：让用例盯过滤结果，而不是盯 dataclass 形状。"""
        return {entry.run.run_id for entry in self.page(**request).items}

    def next_page(self, page: ReportPage, **request: Any) -> ReportPage:
        return self.page(after_created_at=page.next_created_at, after_run_id=page.next_run_id, **request)

    def walk(self, *, limit: int, oldest: bool, **filters: Any) -> tuple[list[Indexed], int, set[int]]:
        """按游标翻到底：返回 (看到的行, 页数, 每页观察到的命中总量)。

        每页的 ``total`` 必须一致——游标只决定「从哪儿继续」，不该改变命中总量。
        """
        seen: list[Indexed] = []
        pages = 0
        totals: set[int] = set()
        cursor: ReportPage | None = None
        index = {row.run_id: row for row in self.published_rows.values()}
        while True:
            page = (self.page(limit=limit, oldest_first=oldest, **filters) if cursor is None
                    else self.next_page(cursor, limit=limit, oldest_first=oldest, **filters))
            pages += 1
            totals.add(page.total)
            for entry in page.items:
                seen.append(index[entry.run.run_id])
            if page.next_run_id is None:
                assert page.next_created_at is None
                return seen, pages, totals
            if len(seen) > len(self.published_rows) or pages > len(self.published_rows) + 1:
                raise AssertionError("游标翻页无法收敛：重复行或空页死循环")
            cursor = page

    def seed(self) -> Seeded:
        """7 条已发布 + 2 条不该出现在索引里的 Run；created_at 由测试固定。"""
        rows: list[Indexed] = []

        def record(run: LogicalRun, state: RunState, created_at: datetime, workflow_id: str, alias: str) -> Indexed:
            row = Indexed(run.run_id, created_at, state.value, self.revisions[alias][0], workflow_id)
            rows.append(row)
            self.published_rows[row.run_id] = row
            return row

        published = [
            ("fifo_full", "a", RunState.PASSED, BASE),
            ("fifo_legacy", "a", RunState.PASSED, BASE + timedelta(days=1)),
            ("fifo-full", "a", RunState.FAILED, BASE + timedelta(days=2)),
            ("fifo_timeout", "b", RunState.TIMEOUT, BASE + timedelta(days=3)),
            ("fifo_blocked", "b", RunState.BLOCKED, BASE + timedelta(days=3)),
            ("fifo_canceled", "b", RunState.CANCELED, BASE + timedelta(days=4)),
            ("fifo_pass", "b", RunState.PASSED, BASE + timedelta(days=5)),
        ]
        legacy_run_id = ""
        for workflow_id, alias, state, created_at in published:
            run = self.submit(alias, workflow_id, f"seed-{workflow_id}")
            publication = self._simulation(run)
            entries: tuple[tuple[str, StageState, str | None, StagePublication | None], ...] = (
                ("simulation", StageState.PASSED, None, publication),
            )
            if state is RunState.FAILED:
                entries = (*entries, ("formal", StageState.FAILED, "tool_not_installed", None))
            plan = GenerationPlan(1, state, entries)
            if workflow_id == "fifo_legacy":
                # 追加账本前的历史成功 Run：只有原指针，没有 platform_unified_run_manifests 行。
                self.publish(run, state=state, created_at=created_at, generations=(plan,), ledger=False)
                legacy_run_id = run.run_id
            else:
                self.publish(run, state=state, created_at=created_at, generations=(plan,))
            record(run, state, created_at, workflow_id, alias)

        hidden = []
        running = self.submit("a", "fifo_running", "seed-running")
        self._update(running.run_id, state=RunState.RUNNING.value, finished_at=None)
        hidden.append(running.run_id)
        dangling = self.submit("a", "fifo_dangling", "seed-dangling")
        self._update(dangling.run_id, state=RunState.FAILED.value, finished_at=BASE.replace(tzinfo=None))
        hidden.append(dangling.run_id)

        tied = tuple(sorted(
            row.run_id for row in rows if row.created_at == BASE + timedelta(days=3)
        ))
        return Seeded(tuple(rows), tuple(hidden), tied, legacy_run_id)

    def full_run(self, key: str = "full-detail") -> LogicalRun:
        """一条四阶段全量 Run，带两个已发布代次（gen1 只有仿真，gen2 全量）。"""
        run = self.submit("a", "fifo_report_full", key)
        sim = self._simulation(run, with_waveform=True)
        synth = self._advanced(run, StageKind.SYNTHESIS, {
            "synthesis_stat": SYNTH_STAT, "netlist_json": SYNTH_NETLIST, "netlist_verilog": SYNTH_VERILOG,
            "synthesis_log": SYNTH_LOG,
        }, {"cells": 2, "cell_types": {"DFF": 1, "$mux": 1}})
        formal = self._advanced(run, StageKind.FORMAL, {
            "formal_status": FORMAL_STATUS, "formal_engine": FORMAL_LOG,
            "formal_inventory": FORMAL_INVENTORY,
        }, {"assertions": 1, "covers": 1})
        first = GenerationPlan(1, RunState.FAILED, (("simulation", StageState.PASSED, None, sim),))
        head = GenerationPlan(2, RunState.PASSED, (
            ("lint", StageState.PASSED, None, self._lint(run)),
            ("simulation", StageState.PASSED, None, sim),
            ("formal", StageState.PASSED, None, formal),
            ("synthesis", StageState.PASSED, None, synth),
        ))
        self.publish(run, state=RunState.PASSED, created_at=BASE, generations=(first, head))
        return run


# ------------------------------------------------------------------- 报告索引


def test_report_index_walks_the_whole_workspace_without_gaps(storage: UnifiedMySQLFixture) -> None:
    fx = Harness(storage)
    seeded = fx.seed()
    expected_desc = sorted(seeded.published, key=lambda row: (row.created_at, row.run_id), reverse=True)
    expected_asc = sorted(seeded.published, key=lambda row: (row.created_at, row.run_id))

    seen, pages, totals = fx.walk(limit=2, oldest=False)
    assert len(seeded.published) == 7 and pages == 4 and totals == {7}
    assert [row.run_id for row in seen] == [row.run_id for row in expected_desc]
    assert len({row.run_id for row in seen}) == len(seen)
    # 两条同 created_at 的 Run 只能靠 run_id 定序：不能漏、不能重复、不能随机翻。
    tied_desc = [row.run_id for row in seen if row.run_id in seeded.tied]
    assert tied_desc == sorted(seeded.tied, reverse=True)

    asc, asc_pages, asc_totals = fx.walk(limit=3, oldest=True)
    assert [row.run_id for row in asc] == [row.run_id for row in expected_asc]
    assert asc_pages == 3 and asc_totals == {7}

    # 过滤命中量同样与游标无关：翻页期间 total 只反映 states/design_id/q 条件。
    _, passed_pages, passed_totals = fx.walk(limit=1, oldest=False, states=("PASSED",))
    assert passed_pages == 3 and passed_totals == {3}

    # published_at 只来自账本；legacy 指针没有账本行时必须是 None，不能编一个时间。
    with fx.opened.database.connection() as conn:
        ledger = fx.opened.database.fetch_all(
            conn, "SELECT run_id,generation,state,ref_json,published_at FROM platform_unified_run_manifests "
                  "WHERE scope_key=%s ORDER BY run_id,generation", (fx.scope.scope_key,),
        )
    registered = {str(row["run_id"]) for row in ledger}
    entries = {entry.run.run_id: entry for entry in fx.page(limit=100).items}
    assert seeded.legacy_run_id not in registered
    assert entries[seeded.legacy_run_id].published_at is None
    assert all(entry.published_at is not None and entry.published_at.tzinfo is UTC
               for run_id, entry in entries.items() if run_id in registered)
    # 账本登记的 state 是清单里的 Run 状态；索引行的 Run 状态必须与之一致（legacy 除外）。
    for row in ledger:
        entry = entries.get(str(row["run_id"]))
        assert entry is not None and entry.run.state.value == row["state"]


def test_report_index_filters_happen_in_the_database(storage: UnifiedMySQLFixture) -> None:
    fx = Harness(storage)
    seeded = fx.seed()
    by_state: dict[str, set[str]] = {}
    for row in seeded.published:
        by_state.setdefault(row.state, set()).add(row.run_id)

    assert fx.ids(limit=100, states=("FAILED",)) == by_state["FAILED"]
    both = fx.page(limit=100, states=("FAILED", "TIMEOUT"))
    assert {entry.run.run_id for entry in both.items} == by_state["FAILED"] | by_state["TIMEOUT"]
    assert both.total == len(by_state["FAILED"]) + len(by_state["TIMEOUT"])

    design_a = fx.revisions["a"][0]
    design_rows = {row.run_id for row in seeded.published if row.design_id == design_a}
    assert fx.ids(limit=100, design_id=design_a) == design_rows

    workflow_rows = {row.run_id for row in seeded.published if row.workflow_id == "fifo_pass"}
    assert fx.ids(limit=100, workflow_id="fifo_pass") == workflow_rows

    # 未发布/未结束的 Run 永远不进索引：清单指针缺失或代次不符都被挡在 SQL 里。
    listed = fx.ids(limit=100)
    assert listed == {row.run_id for row in seeded.published}
    assert not listed & set(seeded.hidden)


def test_report_search_escapes_like_wildcards(storage: UnifiedMySQLFixture) -> None:
    fx = Harness(storage)
    seeded = fx.seed()
    underscore = {row.run_id for row in seeded.published if row.workflow_id == "fifo_full"}
    wildcard_bait = {row.run_id for row in seeded.published if row.workflow_id == "fifo-full"}
    assert underscore and wildcard_bait

    hits = fx.ids(limit=100, query="fifo_full")
    # 没有转义的话 ``_`` 会退化成单字符通配，把只相差一个字符的 fifo-full 一起捞出来。
    assert hits == underscore
    assert not hits & wildcard_bait
    assert fx.page(limit=100, query="%").total == 0
    assert fx.page(limit=100, query="fifo_full%").total == 0
    assert fx.page(limit=100, query="fifo_canceled").total == 1


def test_report_query_rejects_out_of_contract_requests(storage: UnifiedMySQLFixture) -> None:
    fx = Harness(storage)
    fx.seed()
    with pytest.raises(InvalidRequestError, match="报告列表上限"):
        fx.page(limit=0)
    with pytest.raises(InvalidRequestError, match="报告列表上限"):
        fx.page(limit=101)
    with pytest.raises(InvalidRequestError, match="运行状态"):
        fx.page(limit=10, states=("NOT_A_STATE",))
    # 游标必须成对：只给一半等于让 SQL 猜排序锚点。
    with pytest.raises(InvalidRequestError, match="同时给出"):
        fx.page(limit=10, after_run_id="1" * 32)
    with pytest.raises(InvalidRequestError, match="同时给出"):
        fx.page(limit=10, after_created_at=BASE)
    with pytest.raises(InvalidRequestError, match="工作区"):
        fx.service.page(
            scope=ResourceScope.project_scope("it-reports", "chip"), request=ReportQuery(limit=10),
        )


# ------------------------------------------------------------------- 子资源


def test_report_detail_and_subresources_read_verified_bucket_bytes(
    storage: UnifiedMySQLFixture,
) -> None:
    fx = Harness(storage)
    run = fx.full_run()
    detail = fx.service.detail(scope=fx.scope, run_id=run.run_id)

    assert detail.head.version == 2 and detail.head.published_state == "PASSED"
    assert detail.head.current_state == "PASSED"
    assert [stage.stage_id for stage in detail.stages] == ["lint", "simulation", "formal", "synthesis"]
    assert detail.head.size_bytes > 0 and detail.head.checksum.startswith("sha256:")

    cases = fx.service.testcases(scope=fx.scope, run_id=run.run_id).payload
    assert cases is not None and cases.counts == NATIVE and cases.consistent is True
    assert len(cases.rows) == NATIVE.tests == 7
    assert cases.source.checksum == sha256_of(RESULTS_XML)
    assert cases.source.size_bytes == len(RESULTS_XML)

    formal = fx.service.formal(scope=fx.scope, run_id=run.run_id).payload
    assert formal is not None and formal.native_status == "PASS"
    assert formal.verdict is Verdict.PASS and formal.signoff is False and formal.simulation_pass is False
    assert formal.metrics == {"assertions": 1, "covers": 1}

    synthesis = fx.service.synthesis(scope=fx.scope, run_id=run.run_id).payload
    native_synth = verify_synthesis_outputs(SYNTH_STAT.decode(), SYNTH_NETLIST, top="fifo")
    assert synthesis is not None and synthesis.cells == native_synth["cells"]
    assert synthesis.cell_types == native_synth["cell_types"] and synthesis.top_module == "fifo"

    index = fx.service.waveform_index(scope=fx.scope, run_id=run.run_id).payload
    native_wave = index_waveform(WAVEFORM_VCD)
    assert index is not None and index.change_count == native_wave.change_count > 0
    assert index.last_time == native_wave.last_time and index.time_unit_fs == native_wave.header.time_unit_fs
    picked = tuple(signal.path for signal in native_wave.header.signals if signal.path in ("fifo.clk", "fifo.rst"))
    window = fx.service.waveform_window(
        scope=fx.scope, run_id=run.run_id, start_time=native_wave.first_time or 0,
        end_time=native_wave.last_time or 0, signals=picked, max_points=40,
    ).payload
    assert window is not None and len(window.points) <= 40 and window.total_points > len(window.points)
    assert window.source.checksum == sha256_of(WAVEFORM_VCD)

    availability = {item.kind: item.availability for item in detail.subresources}
    assert availability["testcases"] == availability["formal"] == availability["synthesis"] == "AVAILABLE"
    assert availability["coverage"] == "NOT_SUPPORTED" and availability["mutation"] == "NOT_PUBLISHED"
    assert availability["waveform_index"] == "AVAILABLE"
    coverage = fx.service.coverage(scope=fx.scope, run_id=run.run_id)
    assert coverage.payload is None and "P8" in (coverage.reason or "")

    # 历史代次只登记了仿真：形式/综合必须回答 NOT_PUBLISHED，不能拿 head 的数字顶替。
    first = fx.service.detail(scope=fx.scope, run_id=run.run_id, version=1)
    assert first.head.version == 1 and first.head.published_state == "FAILED"
    assert [stage.stage_id for stage in first.stages] == ["simulation"]
    assert {item.kind: item.availability for item in first.subresources}["formal"] == "NOT_PUBLISHED"
    assert fx.service.formal(scope=fx.scope, run_id=run.run_id, version=1).availability == "NOT_PUBLISHED"

    with pytest.raises(ResourceNotFoundError, match="指定版本"):
        fx.service.detail(scope=fx.scope, run_id=run.run_id, version=9)


def test_report_comparison_between_two_published_generations(storage: UnifiedMySQLFixture) -> None:
    fx = Harness(storage)
    run = fx.full_run("full-compare")
    comparison = fx.service.compare(scope=fx.scope, run_id=run.run_id, version=None,
                                    with_run_id=run.run_id, with_version=1)
    assert [source.version for source in comparison.sources] == [2, 1]
    assert comparison.comparability_certified is False and comparison.regression_verdict is None
    rows = {row.field: row for row in comparison.rows}
    assert rows["stage.simulation.tests"].relation == "SAME"
    assert rows["stage.simulation.tests"].left == str(NATIVE.tests)
    assert rows["stage.formal.verdict"].relation == "MISSING"
    assert rows["stage.formal.verdict"].right is None
    assert rows["published_state"].relation == "DIFFERENT"
    assert rows["published_state"].left == "PASSED" and rows["published_state"].right == "FAILED"

    for version, with_version in ((None, None), (2, 2), (None, 2), (2, None)):
        with pytest.raises(InvalidRequestError, match="两个不同"):
            fx.service.compare(scope=fx.scope, run_id=run.run_id, version=version,
                               with_run_id=run.run_id, with_version=with_version)
    other = Harness(storage)
    with pytest.raises(ResourceNotFoundError):
        fx.service.compare(scope=fx.scope, run_id=run.run_id, version=None,
                           with_run_id=other.submit("b", "fifo_other", "other-run").run_id, with_version=None)


def test_bucket_tampering_breaks_the_report_chain(storage: UnifiedMySQLFixture) -> None:
    fx = Harness(storage)
    run = fx.submit("b", "fifo_tamper", "tamper-run")
    publication = fx._simulation(run, with_waveform=True)
    waveform = publication.native.waveform
    assert waveform is not None
    fx.publish(
        run, state=RunState.PASSED, created_at=BASE,
        generations=(GenerationPlan(1, RunState.PASSED,
                                    (("simulation", StageState.PASSED, None, publication),)),),
    )
    ref, original = fx.manifests.read_stage_artifact(
        scope=fx.scope, run_id=run.run_id, version=1, stage_id="simulation", name="results",
    )
    assert sha256_of(original) == ref.checksum == sha256_of(RESULTS_XML)
    assert fx.service.testcases(scope=fx.scope, run_id=run.run_id).payload is not None
    assert fx.service.waveform_index(scope=fx.scope, run_id=run.run_id).payload is not None

    backend = fx.opened.artifacts.backend
    assert backend is not None
    # 桶里的字节被换掉：登记摘要复验不过就是完整性事故，报告侧不得降级成空列表。
    backend.put(ref.object_key, b"<tampered results.xml>\n", media_type=ref.media_type)
    with pytest.raises(ArtifactIntegrityError, match="SHA-256"):
        fx.service.testcases(scope=fx.scope, run_id=run.run_id)
    # 波形被换掉时同样断链：VCD 索引只能来自被复验的桶内字节，不能改读本地缓存。
    backend.put(waveform.object_key, b"$date bogus $end\n", media_type=waveform.media_type)
    with pytest.raises(ArtifactIntegrityError, match="SHA-256"):
        fx.service.waveform_index(scope=fx.scope, run_id=run.run_id)
