"""已发布清单的报告投影：全量索引、任意两版比较、原生子资源。

本模块只读，且只信两类来源：

* **清单文档**：:meth:`app.workflow.unified.manifest.RunManifestStore.read_document`
  已经证明「数据库登记的版本」与「对象存储里 SHA-256 复验通过的字节」是同一份；
* **原生报告字节**：只有清单里登记的 :class:`StagedArtifact` 引用才会被重新读取，
  读到后仍按各自工具的解析器复算，复算结果与发布时登记的指标不一致即报错。

因此报告中出现的任何数字都来自工具产物，不来自 Run 状态、退出码或前端推断。
覆盖率与变异在统一清单合同里没有登记的输出端口，只能报 ``NOT_PUBLISHED`` /
``NOT_SUPPORTED``，不得用形式或仿真结论顶替（红线 8、9）。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Self

from pydantic import Field, model_validator

from app.errors import (
    ArtifactIntegrityError,
    ConfigurationError,
    FormalReportError,
    InvalidRequestError,
    ResourceNotFoundError,
    ToolError,
)
from app.models.enums import Verdict
from app.models.results import SimulationCounts
from app.security.scope import ResourceScope
from app.storage.unified_artifacts import StagedArtifact
from app.tools.eda import sby, yosys
from app.tools.eda.netlist_slice import GateNetlistSlice, gate_netlist_slice
from app.tools.eda.results_xml import TestcaseDetail, testcase_details
from app.tools.eda.vcd_index import VcdIndex, VcdWindow, index_waveform, sample_waveform
from app.workflow.unified.evidence import AdvancedEvidence
from app.workflow.unified.manifest import ManifestDocument, ManifestStageDoc, RunManifestStore
from app.workflow.unified.models import Checksum, Contract, Name, StableId
from app.workflow.unified.runs import LogicalRunStore, ReportPage, ReportQuery

#: 报告子资源的可用性口径；NOT_SUPPORTED 表示有产物但服务端没有可复核的解析器。
Availability = Literal["AVAILABLE", "NOT_PUBLISHED", "NOT_SUPPORTED"]
MAX_PAGE_LIMIT = 100
#: 清单里可能出现的覆盖率/变异产物名片段；只用于判定可用性，不用于解析数字。
_COVERAGE_NAMES = frozenset({"coverage"})
_MUTATION_NAMES = frozenset({"mutation"})


@dataclass(frozen=True)
class VersionedDocument:
    """一次读取的完整上下文：当前 Run 状态 + 被固定的清单文档。"""

    current_state: str
    document: ManifestDocument


class ArtifactSource(Contract):
    """子资源引用的来源；客户端可据此走既有下载端点复核同一份字节。"""

    stage_id: Name
    name: Name
    filename: str
    checksum: Checksum
    size_bytes: int = Field(ge=0)
    attempt_id: StableId
    fence: int = Field(ge=1)

    @classmethod
    def of(cls, stage_id: str, ref: StagedArtifact) -> Self:
        return cls(
            stage_id=stage_id, name=ref.name, filename=ref.filename, checksum=ref.checksum,
            size_bytes=ref.size_bytes, attempt_id=ref.attempt.attempt_id, fence=ref.attempt.fence,
        )


class TestcaseRow(Contract):
    suite: str = Field(max_length=256)
    classname: str = Field(max_length=256)
    name: str = Field(max_length=256)
    status: Literal["PASSED", "FAILED", "ERROR", "SKIPPED"]
    seconds: float | None = Field(default=None, ge=0)
    message_head: str = Field(max_length=256)


class TestcasePayload(Contract):
    rows: tuple[TestcaseRow, ...] = Field(max_length=2000)
    counts: SimulationCounts
    expected_tests: int = Field(gt=0)
    verdict: Verdict
    consistent: bool
    source: ArtifactSource

    @model_validator(mode="after")
    def rows_match_counts(self) -> Self:
        derived = SimulationCounts(
            tests=len(self.rows),
            failures=sum(row.status in {"FAILED", "ERROR"} for row in self.rows),
            skipped=sum(row.status == "SKIPPED" for row in self.rows),
        )
        if derived != self.counts or not self.consistent:
            raise ValueError("用例明细与原生计数不一致，拒绝作为报告输出")
        return self


class FormalPayload(Contract):
    stage_id: Name
    verdict: Verdict
    metrics: dict[str, int] = Field(min_length=2, max_length=2)
    native_status: Literal["PASS", "FAIL", "UNKNOWN", "ERROR"]
    mode: Literal["bmc"] = "bmc"
    signoff: Literal[False] = False
    simulation_pass: Literal[False] = False
    evidence: tuple[ArtifactSource, ...] = Field(min_length=1, max_length=8)


class SynthesisPayload(Contract):
    stage_id: Name
    verdict: Verdict
    cells: int = Field(ge=0)
    cell_types: dict[str, int] = Field(max_length=4096)
    top_module: str | None = None
    signoff: Literal[False] = False
    simulation_pass: Literal[False] = False
    evidence: tuple[ArtifactSource, ...] = Field(min_length=1, max_length=8)


class NetlistSlicePayload(Contract):
    source: ArtifactSource
    slice: GateNetlistSlice


class WaveformSignalView(Contract):
    symbol: str = Field(min_length=1, max_length=8)
    name: str = Field(max_length=256)
    path: str = Field(max_length=512)
    kind: str = Field(max_length=32)
    width: int | None = Field(default=None, ge=1)
    array_range: str | None = Field(default=None, max_length=64)
    initial: str | None = Field(default=None, max_length=256)
    changes: int = Field(ge=0)


class WaveformIndexPayload(Contract):
    stage_id: Name
    signals: tuple[WaveformSignalView, ...] = Field(max_length=4096)
    change_count: int = Field(ge=0)
    first_time: int | None = Field(default=None, ge=0)
    last_time: int | None = Field(default=None, ge=0)
    timescale: str | None = Field(default=None, max_length=32)
    time_unit_fs: int | None = Field(default=None, ge=1)
    signals_truncated: bool
    never_changed: tuple[str, ...] = Field(max_length=4096)
    source: ArtifactSource


class WaveformPoint(Contract):
    time: int = Field(ge=0)
    symbol: str = Field(min_length=1, max_length=8)
    value: str = Field(min_length=1, max_length=256)
    radix: Literal["single", "binary", "real"]


class WaveformSample(Contract):
    symbol: str = Field(min_length=1, max_length=8)
    value: str | None = Field(default=None, max_length=256)
    radix: Literal["single", "binary", "real"] | None = None
    last_time: int | None = Field(default=None, ge=0)
    source: Literal["stream", "header", "unknown"]


class WaveformWindowPayload(Contract):
    stage_id: Name
    start_time: int = Field(ge=0)
    end_time: int = Field(ge=0)
    points: tuple[WaveformPoint, ...] = Field(max_length=200_000)
    total_points: int = Field(ge=0)
    truncated: bool
    starts: tuple[WaveformSample, ...] = Field(max_length=4096)
    source: ArtifactSource


class SubResourceView[T: (TestcasePayload, FormalPayload, SynthesisPayload, NetlistSlicePayload,
                         WaveformIndexPayload, WaveformWindowPayload)](Contract):
    """统一的子资源信封：不可用时必须给出理由，绝不返回空对象冒充成功。"""

    kind: Name
    availability: Availability
    reason: str | None = Field(default=None, max_length=512)
    payload: T | None = None

    @model_validator(mode="after")
    def consistency(self) -> Self:
        if self.availability == "AVAILABLE":
            if self.reason is not None:
                raise ValueError("可用子资源不得附带不可用理由")
            return self
        if self.payload is not None or self.reason is None:
            raise ValueError("不可用子资源必须说明理由且不得携带正文")
        return self


class ReportStage(Contract):
    stage_id: Name
    state: str
    reason: str | None
    outcome: str | None
    native_kind: str | None
    summary: str | None = Field(default=None, max_length=512)
    metrics: dict[str, int] = {}
    artifacts: tuple[ArtifactSource, ...] = Field(max_length=32)


class ReportHead(Contract):
    run_id: StableId
    version: int = Field(ge=1)
    checksum: Checksum
    size_bytes: int = Field(gt=0)
    published_state: str
    current_state: str


class ReportDetail(Contract):
    head: ReportHead
    design_id: StableId
    design_revision_id: StableId
    snapshot_hash: Checksum
    binding_checksum: Checksum
    workflow_sha256: Checksum
    runtime_profile: Name
    runtime_profile_version: int = Field(ge=1)
    top_module: str | None = None
    stages: tuple[ReportStage, ...] = Field(max_length=64)
    subresources: tuple[SubResourceView, ...] = Field(max_length=16)


class ComparisonSource(Contract):
    run_id: StableId
    version: int = Field(ge=1)
    checksum: Checksum


class ComparisonRow(Contract):
    field: str = Field(max_length=256)
    left: str | None = Field(default=None, max_length=512)
    right: str | None = Field(default=None, max_length=512)
    relation: Literal["SAME", "DIFFERENT", "MISSING"]


class ReportComparison(Contract):
    """服务端比较只列事实差异；不宣称可比性，也不产出回归结论。"""

    schema_version: Literal[1] = 1
    kind: Literal["server_manifest_comparison"] = "server_manifest_comparison"
    sources: tuple[ComparisonSource, ...] = Field(min_length=2, max_length=2)
    rows: tuple[ComparisonRow, ...] = Field(max_length=512)
    comparability_certified: Literal[False] = False
    regression_verdict: Literal[None] = None


def manifest_facts(document: ManifestDocument) -> dict[str, str]:
    """清单 → 平铺事实；与前端逐条核对用，缺项不填 0。"""
    facts = {
        "published_state": document.state.value,
        "design_id": document.design_id,
        "design_revision_id": document.design_revision_id,
        "snapshot_hash": document.snapshot_hash,
        "binding_checksum": document.binding_checksum,
        "workflow_sha256": document.workflow_sha256,
        "runtime": f"{document.spec.runtime_profile}@{document.spec.runtime_profile_version}",
    }
    if document.spec.top_module is not None:
        facts["top_module"] = document.spec.top_module
    for entry in document.stages:
        prefix = f"stage.{entry.stage_id}"
        facts[f"{prefix}.state"] = entry.state.value
        publication = entry.publication
        if publication is None:
            continue
        facts[f"{prefix}.outcome"] = publication.outcome.value
        facts[f"{prefix}.kind"] = publication.kind.value
        native = publication.native
        facts[f"{prefix}.verdict"] = native.verdict.value
        if (simulation := publication.simulation) is not None:
            for key, value in simulation.counts.model_dump().items():
                facts[f"{prefix}.{key}"] = str(value)
            facts[f"{prefix}.expected_tests"] = str(simulation.expected_tests)
        if (lint := publication.lint) is not None:
            facts[f"{prefix}.errors"] = str(lint.errors)
            facts[f"{prefix}.warnings"] = str(lint.warnings)
        if (advanced := publication.advanced) is not None:
            for key, value in advanced.metrics.items():
                if isinstance(value, dict):
                    for child, count in value.items():
                        facts[f"{prefix}.{key}.{child}"] = str(count)
                else:
                    facts[f"{prefix}.{key}"] = str(value)
    return facts


def compare_documents(left: VersionedDocument, right: VersionedDocument) -> ReportComparison:
    """两侧事实并集逐键比较；任一侧缺失记 MISSING，不当作 0 也不当作相同。"""
    a, b = manifest_facts(left.document), manifest_facts(right.document)
    rows = []
    for field in sorted(set(a) | set(b)):
        value_a, value_b = a.get(field), b.get(field)
        relation = ("MISSING" if value_a is None or value_b is None
                    else "SAME" if value_a == value_b else "DIFFERENT")
        rows.append(ComparisonRow(field=field, left=value_a, right=value_b, relation=relation))
    sources = tuple(
        ComparisonSource(
            run_id=doc.document.run_id, version=doc.document.generation, checksum=doc.document.ref.checksum,
        )
        for doc in (left, right)
    )
    return ReportComparison(sources=sources, rows=tuple(rows))


class UnifiedReportService:
    """报告读口：列表、详情、比较与原生子资源装配。不写库、不改产物。"""

    def __init__(self, *, runs: LogicalRunStore, manifests: RunManifestStore) -> None:
        self._runs = runs
        self._manifests = manifests

    def page(self, *, scope: ResourceScope, request: ReportQuery) -> ReportPage:
        return self._runs.list_reports(scope=scope, request=request)

    def detail(self, *, scope: ResourceScope, run_id: str, version: int | None = None) -> ReportDetail:
        context = self._document(scope=scope, run_id=run_id, version=version)
        document = context.document
        stages = tuple(_stage_view(entry) for entry in document.stages)
        return ReportDetail(
            head=ReportHead(
                run_id=document.run_id, version=document.generation, checksum=document.ref.checksum,
                size_bytes=document.ref.size_bytes, published_state=document.state.value,
                current_state=context.current_state,
            ),
            design_id=document.design_id, design_revision_id=document.design_revision_id,
            snapshot_hash=document.snapshot_hash, binding_checksum=document.binding_checksum,
            workflow_sha256=document.workflow_sha256, runtime_profile=document.spec.runtime_profile,
            runtime_profile_version=document.spec.runtime_profile_version,
            top_module=document.spec.top_module, stages=stages,
            subresources=self._availability(document),
        )

    def compare(self, *, scope: ResourceScope, run_id: str, version: int | None, with_run_id: str,
                with_version: int | None) -> ReportComparison:
        left = self._document(scope=scope, run_id=run_id, version=version)
        right = self._document(scope=scope, run_id=with_run_id, version=with_version)
        # 版本要先把 None 解析成各自的权威 head 再比：显式写 head 也不能绕过自比。
        if (left.document.run_id, left.document.generation) == (right.document.run_id, right.document.generation):
            raise InvalidRequestError("比较需要两个不同的清单版本", run_id=run_id,
                                     with_run_id=with_run_id, version=left.document.generation)
        return compare_documents(left, right)

    def testcases(self, *, scope: ResourceScope, run_id: str, version: int | None = None,
                  stage_id: str | None = None) -> SubResourceView[TestcasePayload]:
        context = self._document(scope=scope, run_id=run_id, version=version)
        entry = self._simulation_stage(context.document, stage_id)
        if entry is None:
            return _unavailable("testcases", "清单里没有已发布的仿真证据，没有可解析的 results.xml。")
        publication = entry.publication
        assert publication is not None and publication.simulation is not None
        ref, data = self._manifests.read_stage_artifact(
            scope=scope, run_id=run_id, version=context.document.generation,
            stage_id=entry.stage_id, name=publication.simulation.result.name,
        )
        rows = tuple(TestcaseRow(
            suite=row.suite, classname=row.classname, name=row.name, status=row.status,
            seconds=row.seconds, message_head=row.message_head,
        ) for row in _testcase_rows(data))
        counts = publication.simulation.counts
        derived = SimulationCounts(
            tests=len(rows),
            failures=sum(row.status in {"FAILED", "ERROR"} for row in rows),
            skipped=sum(row.status == "SKIPPED" for row in rows),
        )
        if derived != counts:
            # 明细重算与发布时登记的计数不符说明字节或登记被换过；拒绝出报告，不改数字。
            raise ArtifactIntegrityError(
                "results.xml 明细与该版本登记的计数不符",
                run_id=run_id, version=context.document.generation, stage_id=entry.stage_id,
            )
        return SubResourceView(
            kind="testcases", availability="AVAILABLE",
            payload=TestcasePayload(
                rows=rows, counts=derived, expected_tests=publication.simulation.expected_tests,
                verdict=publication.simulation.verdict, consistent=True,
                source=ArtifactSource.of(entry.stage_id, ref),
            ),
        )

    def formal(self, *, scope: ResourceScope, run_id: str, version: int | None = None,
               stage_id: str | None = None) -> SubResourceView[FormalPayload]:
        context = self._document(scope=scope, run_id=run_id, version=version)
        entry = self._advanced_stage(context.document, "formal", stage_id)
        if entry is None:
            return _unavailable("formal", "该清单没有已发布的形式验证阶段证据。")
        advanced = entry.publication.advanced
        assert advanced is not None
        generation = context.document.generation
        refs = _registered_refs(advanced)
        status = self._bytes(scope, run_id, generation, entry, "formal_status")
        engine = refs.get("formal_engine")
        if engine is None:
            return _unavailable("formal", "形式阶段缺少已登记的原生引擎日志引用。")
        log = self._bytes(scope, run_id, generation, entry, engine.name)
        try:
            native_status = sby.verify_native_status(
                status.decode("utf-8"), log.decode("utf-8"), "bmc",
                expected_covers=advanced.metrics.get("covers", 0),
            )
        except (FormalReportError, ToolError, UnicodeDecodeError) as exc:
            raise ArtifactIntegrityError("已发布的形式证据无法复算原生结论") from exc
        if (native_status == "PASS") != (advanced.verdict is Verdict.PASS):
            raise ArtifactIntegrityError("原生 SBY 结论与清单登记的判定不符")
        return SubResourceView(
            kind="formal", availability="AVAILABLE",
            payload=FormalPayload(
                stage_id=entry.stage_id, verdict=advanced.verdict, metrics=dict(advanced.metrics),
                native_status=native_status,
                evidence=tuple(
                    ArtifactSource.of(entry.stage_id, ref)
                    for ref in (advanced.result, engine, advanced.tool_execution, advanced.input_receipt)
                ),
            ),
        )

    def synthesis(self, *, scope: ResourceScope, run_id: str, version: int | None = None,
                  stage_id: str | None = None) -> SubResourceView[SynthesisPayload]:
        context = self._document(scope=scope, run_id=run_id, version=version)
        entry = self._advanced_stage(context.document, "synthesis", stage_id)
        if entry is None:
            return _unavailable("synthesis", "该清单没有已发布的综合阶段证据。")
        advanced = entry.publication.advanced
        assert advanced is not None
        # result 与 attachments 谁是 stat、谁是网表取决于登记顺序，只按名字取。
        refs = _registered_refs(advanced)
        if not {"synthesis_stat", "netlist_json"} <= refs.keys():
            return _unavailable("synthesis", "综合阶段缺少 stat 报告或 JSON 网表引用。")
        generation = context.document.generation
        stat = self._bytes(scope, run_id, generation, entry, "synthesis_stat").decode("utf-8")
        netlist = self._bytes(scope, run_id, generation, entry, "netlist_json")
        top = context.document.spec.top_module
        if top is None:
            return _unavailable("synthesis", "清单未冻结 top 模块，无法按登记口径复算 cell 指标。")
        try:
            metrics = yosys.verify_synthesis_outputs(stat, netlist, top=top)
        except (ToolError, ConfigurationError) as exc:
            raise ArtifactIntegrityError("已发布的综合证据无法复算 cell 指标") from exc
        if metrics.get("cells") != advanced.metrics.get("cells") or (
                metrics.get("cell_types") != advanced.metrics.get("cell_types")):
            raise ArtifactIntegrityError("原生 stat 与清单登记的 cell 指标不符")
        return SubResourceView(
            kind="synthesis", availability="AVAILABLE",
            payload=SynthesisPayload(
                stage_id=entry.stage_id, verdict=advanced.verdict, cells=metrics["cells"],
                cell_types=dict(metrics["cell_types"]), top_module=top,
                evidence=tuple(
                    ArtifactSource.of(entry.stage_id, ref)
                    for ref in (advanced.result, *advanced.attachments, advanced.tool_execution)
                ),
            ),
        )

    def netlist_slice(self, *, scope: ResourceScope, run_id: str, version: int, stage_id: str,
                      path: tuple[str, ...], instance: str | None, net: str | None
                      ) -> SubResourceView[NetlistSlicePayload]:
        context = self._document(scope=scope, run_id=run_id, version=version)
        entry = self._advanced_stage(context.document, "synthesis", stage_id)
        if entry is None or entry.publication is None:
            return _unavailable("netlist_slice", "该清单没有已发布的综合阶段证据。")
        top = context.document.spec.top_module
        ref = next((item.ref for item in entry.publication.outputs
                    if item.artifact_type == "yosys-netlist" and item.ref.filename == "netlist.json"), None)
        if ref is None or top is None:
            return _unavailable("netlist_slice", "该清单没有登记可定位的 Yosys 网表。")
        raw = self._bytes(scope, run_id, context.document.generation, entry, ref.name)
        try:
            result = gate_netlist_slice(raw, top=top, path=path, instance=instance, net=net)
        except (ValueError, TypeError, KeyError, AttributeError, RecursionError) as exc:
            raise ArtifactIntegrityError("无法从已发布的 Yosys 网表读取局部连接") from exc
        return SubResourceView(kind="netlist_slice", availability="AVAILABLE", payload=NetlistSlicePayload(
            source=ArtifactSource.of(entry.stage_id, ref), slice=result,
        ))

    def coverage(self, *, scope: ResourceScope, run_id: str, version: int | None = None) -> SubResourceView:
        context = self._document(scope=scope, run_id=run_id, version=version)
        return _tool_report_presence(context.document, "coverage", _COVERAGE_NAMES, "覆盖率")

    def mutation(self, *, scope: ResourceScope, run_id: str, version: int | None = None) -> SubResourceView:
        context = self._document(scope=scope, run_id=run_id, version=version)
        return _tool_report_presence(context.document, "mutation", _MUTATION_NAMES, "变异测试")

    def waveform_index(self, *, scope: ResourceScope, run_id: str, version: int | None = None,
                       stage_id: str | None = None) -> SubResourceView[WaveformIndexPayload]:
        context = self._document(scope=scope, run_id=run_id, version=version)
        located = self._waveform(context.document, stage_id)
        if located is None:
            return _unavailable("waveform_index", "该清单没有登记波形，或波形超过索引预算。")
        entry, ref = located
        data = self._bytes(scope, run_id, context.document.generation, entry, ref.name)
        return SubResourceView(
            kind="waveform_index", availability="AVAILABLE",
            payload=_index_payload(entry.stage_id, index_waveform(data), ArtifactSource.of(entry.stage_id, ref)),
        )

    def waveform_window(self, *, scope: ResourceScope, run_id: str, start_time: int, end_time: int,
                        version: int | None = None, stage_id: str | None = None,
                        signals: tuple[str, ...] | None = None,
                        max_points: int = 20_000) -> SubResourceView[WaveformWindowPayload]:
        if not 0 <= start_time <= end_time:
            raise InvalidRequestError("采样窗口必须是非负且递增的时间区间")
        if not 1 <= max_points <= 200_000:
            raise InvalidRequestError("采样点数预算越界")
        context = self._document(scope=scope, run_id=run_id, version=version)
        located = self._waveform(context.document, stage_id)
        if located is None:
            return _unavailable("waveform_window", "该清单没有登记波形，无法按时间窗取样。")
        entry, ref = located
        data = self._bytes(scope, run_id, context.document.generation, entry, ref.name)
        index = index_waveform(data)
        paths = {signal.path: signal.symbol for signal in index.header.signals}
        if len(paths) != len(index.header.signals):
            raise ArtifactIntegrityError("波形层级路径不唯一，无法按路径选择信号")
        if signals is None:
            selected = None
        else:
            unknown = sorted({path for path in signals if path not in paths})
            if unknown:
                raise InvalidRequestError("请求的波形路径未在清单波形里声明", paths=unknown[:5])
            selected = tuple(dict.fromkeys(paths[path] for path in signals))
        window = sample_waveform(data, start_time=start_time, end_time=end_time, symbols=selected,
                                 max_points=max_points)
        return SubResourceView(
            kind="waveform_window", availability="AVAILABLE",
            payload=_window_payload(entry.stage_id, window, ArtifactSource.of(entry.stage_id, ref)),
        )

    def _document(self, *, scope: ResourceScope, run_id: str, version: int | None) -> VersionedDocument:
        run = self._runs.get(scope=scope, run_id=run_id)
        if run is None:
            raise ResourceNotFoundError("逻辑 Run 不存在")
        selected = version if version is not None else (
            run.manifest.version if run.manifest is not None else None
        )
        if selected is None:
            raise ResourceNotFoundError("该 Run 尚未发布权威清单")
        return VersionedDocument(current_state=run.state.value,
                                 document=self._manifests.read_document(scope=scope, run_id=run_id,
                                                                        version=selected))

    def _bytes(self, scope: ResourceScope, run_id: str, version: int, entry: ManifestStageDoc, name: str) -> bytes:
        _, data = self._manifests.read_stage_artifact(
            scope=scope, run_id=run_id, version=version, stage_id=entry.stage_id, name=name,
        )
        return data

    def _simulation_stage(self, document: ManifestDocument, stage_id: str | None) -> ManifestStageDoc | None:
        for entry in document.published():
            publication = entry.publication
            if publication is not None and publication.simulation is not None and (
                    stage_id is None or entry.stage_id == stage_id
            ):
                return entry
        return None

    def _advanced_stage(self, document: ManifestDocument, kind: str,
                        stage_id: str | None) -> ManifestStageDoc | None:
        for entry in document.published():
            publication = entry.publication
            if publication is not None and publication.advanced is not None and (
                    publication.advanced.kind == kind and (stage_id is None or entry.stage_id == stage_id)
            ):
                return entry
        return None

    def _waveform(self, document: ManifestDocument,
                  stage_id: str | None) -> tuple[ManifestStageDoc, StagedArtifact] | None:
        for entry in document.published():
            publication = entry.publication
            if publication is None or publication.simulation is None or (
                    stage_id is not None and entry.stage_id != stage_id
            ):
                continue
            ref = publication.simulation.waveform
            if ref is not None:
                return entry, ref
        return None

    def _availability(self, document: ManifestDocument) -> tuple[SubResourceView, ...]:
        formal = self._advanced_stage(document, "formal", None)
        synthesis = self._advanced_stage(document, "synthesis", None)
        simulation = self._simulation_stage(document, None)
        has_waveform = simulation is not None and simulation.publication is not None and (
            simulation.publication.simulation is not None
            and simulation.publication.simulation.waveform is not None
        )
        return (
            _presence("testcases", simulation is not None, "清单没有已发布的仿真证据。"),
            _presence("formal", formal is not None, "清单没有已发布的形式验证证据。"),
            _presence("synthesis", synthesis is not None, "清单没有已发布的综合证据。"),
            _tool_report_presence(document, "coverage", _COVERAGE_NAMES, "覆盖率"),
            _tool_report_presence(document, "mutation", _MUTATION_NAMES, "变异测试"),
            _presence("waveform_index", has_waveform, "清单没有登记波形引用。"),
        )


def _testcase_rows(data: bytes) -> tuple[TestcaseDetail, ...]:
    return testcase_details(data)


def _registered_refs(advanced: AdvancedEvidence) -> dict[str, StagedArtifact]:
    """原生阶段全部已登记产物按名字索引；名字唯一由清单校验保证。"""
    refs = {advanced.result.name: advanced.result}
    for item in advanced.attachments:
        refs.setdefault(item.name, item)
    return refs


def _stage_view(entry: ManifestStageDoc) -> ReportStage:
    publication = entry.publication
    summary = None
    metrics: dict[str, int] = {}
    native_kind = None
    outcome = None
    artifacts: tuple[ArtifactSource, ...] = ()
    if publication is not None:
        outcome = publication.outcome.value
        native_kind = publication.kind.value
        artifacts = tuple(ArtifactSource.of(entry.stage_id, ref) for ref in publication.artifacts())
        if (simulation := publication.simulation) is not None:
            metrics = {
                "tests": simulation.counts.tests, "failures": simulation.counts.failures,
                "skipped": simulation.counts.skipped, "expected_tests": simulation.expected_tests,
            }
            summary = f"{simulation.counts.tests} tests, {simulation.counts.failures} failures"
        elif (lint := publication.lint) is not None:
            metrics = {"errors": lint.errors, "warnings": lint.warnings}
            summary = f"{lint.errors} errors, {lint.warnings} warnings"
        elif (advanced := publication.advanced) is not None:
            metrics = {key: value if isinstance(value, int) else sum(value.values())
                       for key, value in advanced.metrics.items()}
            summary = f"{advanced.kind.value} · signoff: false"
    return ReportStage(
        stage_id=entry.stage_id, state=entry.state.value, reason=entry.reason, outcome=outcome,
        native_kind=native_kind, summary=summary, metrics=metrics, artifacts=artifacts,
    )


def _unavailable(kind: str, reason: str, *, availability: Availability = "NOT_PUBLISHED") -> SubResourceView:
    return SubResourceView(kind=kind, availability=availability, reason=reason)


def _presence(kind: str, available: bool, reason: str) -> SubResourceView:
    return SubResourceView(kind=kind, availability="AVAILABLE" if available else "NOT_PUBLISHED",
                           reason=None if available else reason)


def _tool_report_presence(document: ManifestDocument, kind: str, names: frozenset[str],
                          label: str) -> SubResourceView:
    """只回答“清单里有没有这类原生产物”，不猜数字、不替代仿真 PASS。"""
    found = tuple(
        ArtifactSource.of(entry.stage_id, artifact)
        for entry in document.published() if entry.publication is not None
        for artifact in entry.publication.artifacts()
        if any(token in f"{artifact.name} {artifact.filename}".lower() for token in names)
    )
    if found:
        return SubResourceView(
            kind=kind, availability="NOT_SUPPORTED",
            reason=(f"清单里有{label}产物引用（{found[0].stage_id}/{found[0].name}），"
                    "但统一合同未登记其判定端口，服务端没有可复核的解析器（P8 未接）。"),
        )
    return SubResourceView(
        kind=kind, availability="NOT_PUBLISHED",
        reason=f"该清单没有{label}产物；相关数字不会由仿真或形式结论推断。",
    )


def _index_payload(stage_id: str, index: VcdIndex, source: ArtifactSource) -> WaveformIndexPayload:
    return WaveformIndexPayload(
        stage_id=stage_id,
        signals=tuple(WaveformSignalView(
            symbol=signal.symbol, name=signal.name, path=signal.path, kind=signal.kind,
            width=signal.width, array_range=signal.array_range, initial=signal.initial,
            changes=signal.changes,
        ) for signal in index.header.signals),
        change_count=index.change_count, first_time=index.first_time, last_time=index.last_time,
        timescale=index.header.timescale, time_unit_fs=index.header.time_unit_fs,
        signals_truncated=index.signals_truncated, never_changed=index.never_changed, source=source,
    )


def _window_payload(stage_id: str, window: VcdWindow, source: ArtifactSource) -> WaveformWindowPayload:
    return WaveformWindowPayload(
        stage_id=stage_id, start_time=window.start_time, end_time=window.end_time,
        points=tuple(WaveformPoint(
            time=point.time, symbol=point.symbol, value=point.value, radix=point.radix,
        ) for point in window.points),
        total_points=window.total_points, truncated=window.truncated,
        starts=tuple(WaveformSample(
            symbol=item.symbol, value=item.value, radix=item.radix, last_time=item.last_time,
            source=item.source,
        ) for item in window.starts),
        source=source,
    )
