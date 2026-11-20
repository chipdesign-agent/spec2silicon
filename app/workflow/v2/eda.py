"""v2 EDA 证据层：覆盖率、形式、综合、SVG 与后端。

四条不加宽的原则：

* 结论只来自工具产物（``results.xml`` / SBY ``status`` / Yosys ``stat.rpt`` /
  OpenROAD ``report_*.rpt``），不解析 RTL 反推；
* 工具缺失、许可证不可用、隔离不可用都保留为独立状态，不降级成 ``FAILED``；
* 综合未成功时电路图与后端直接 ``BLOCKED``，不拿旧网表凑数；
* 多时钟设计不偷选第一个时钟做后端，显式 ``UNSUPPORTED``。
"""
from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

from pydantic import ValidationError

from app.errors import (
    ArtifactIntegrityError,
    ChipDesignError,
    ConfigurationError,
    IsolationUnavailableError,
    ToolNotInstalledError,
    UnsupportedToolError,
)
from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind, ToolStatus
from app.models.formal import FormalReport
from app.runtime.process import ProcessExecutor
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.openroad import OpenROADRunner, PDKConfig, pdk_inputs
from app.tools.eda.probe import EDAEnvironment
from app.tools.eda.sby import SbyRunner
from app.tools.eda.schematic import export_schematic
from app.tools.eda.yosys import SynthReport, YosysRunner
from app.workflow.v2.registry import DesignProfile
from app.workflow.v2.schemas import (
    EDA_STAGES,
    BackendEvidenceV2,
    EdaEvidenceV2,
    EdaStageName,
    FormalEvidenceV2,
    FormalTaskEvidenceV2,
    SchematicEvidenceV2,
    SynthEvidenceV2,
    WorkflowOptionsV2,
)
from app.workflow.v2.simulation import CoverageOutcome

#: 形式环境报告（``probe_environment`` 的 JSON）与 PDK 登记的显式入口；
#: 两者都只读文件，不从厂商安装路径推断（红线 7）。
ENV_FORMAL_ENVIRONMENT = "CDA_V2_FORMAL_ENVIRONMENT"
ENV_PDK_CONFIG = "CDA_V2_PDK_CONFIG"
ENV_EDA_TRUSTED = "CDA_V2_EDA_TRUSTED"
ENV_PDK_ROOT = "PDK_ROOT"

EdaStatus = Literal[
    "PASSED", "FAILED", "BLOCKED", "NOT_INSTALLED", "LICENSE_UNAVAILABLE",
    "UNSUPPORTED", "ERROR", "TIMEOUT",
]
_TOOL_STATUS: dict[str, EdaStatus] = {
    "OK": "PASSED",
    "NOT_INSTALLED": "NOT_INSTALLED",
    "LICENSE_UNAVAILABLE": "LICENSE_UNAVAILABLE",
    "UNSUPPORTED": "UNSUPPORTED",
    "ERROR": "ERROR",
    "TIMEOUT": "TIMEOUT",
}


class CoverageSimulation(Protocol):
    """本模块只用到覆盖率入口；真实实现是 ``CocotbSimulation``。"""

    def coverage(self, *, run_id: str, rtl_path: Path) -> CoverageOutcome: ...


@dataclass(frozen=True)
class EdaOutcome:
    """一个 EDA 阶段的结果：证据 + 需登记的 Artifact + 可复用原始报告。"""

    stage: EdaStageName
    status: EdaStatus
    reason_code: str | None
    artifacts: tuple[ArtifactRef, ...]
    evidence: EdaEvidenceV2 | None
    detail: dict[str, object]
    #: 仅综合阶段携带；电路图与后端必须消费同一份综合报告，不重新综合。
    raw: SynthReport | None = None


def parse_trusted(value: str) -> bool:
    """严格解析可信开关；含糊取值直接拒绝，不默认放行。"""
    normalized = value.strip().lower()
    if normalized in {"", "0", "false", "no", "off"}:
        return False
    if normalized in {"1", "true", "yes", "on"}:
        return True
    raise ConfigurationError("CDA_V2_EDA_TRUSTED 只接受 true/false/1/0", value=value)


def _registered_file(value: str, root: Path, *, label: str) -> Path:
    raw = Path(value)
    path = raw if raw.is_absolute() else root / raw
    if path.is_symlink():
        raise ConfigurationError("登记文件不允许链接", file=str(path), label=label)
    path = path.resolve()
    if not path.is_file():
        raise ToolNotInstalledError("登记文件不存在", file=str(path), label=label)
    return path


def formal_environment_from_env(
    env: Mapping[str, str], root: Path
) -> EDAEnvironment | None:
    """读取显式登记的环境报告；未配置返回 None（阶段记 NOT_INSTALLED）。"""
    value = (env.get(ENV_FORMAL_ENVIRONMENT) or "").strip()
    if not value:
        return None
    path = _registered_file(value, root, label=ENV_FORMAL_ENVIRONMENT)
    if path.stat().st_size > 4 * 1024**2:
        raise ConfigurationError("形式环境报告超过 4 MiB", file=str(path))
    try:
        return EDAEnvironment.model_validate_json(path.read_bytes())
    except (OSError, ValidationError) as exc:
        raise ConfigurationError("形式环境报告未通过结构校验", file=str(path)) from exc


def pdk_config_from_env(env: Mapping[str, str], root: Path, pdk_id: str) -> PDKConfig:
    """从服务端登记文件读取 PDK；未登记即 NOT_INSTALLED，不猜目录布局。"""
    value = (env.get(ENV_PDK_CONFIG) or "").strip()
    if not value:
        raise ToolNotInstalledError("CDA_V2_PDK_CONFIG 未配置")
    path = _registered_file(value, root, label=ENV_PDK_CONFIG)
    if path.stat().st_size > 1024**2:
        raise ConfigurationError("PDK 登记文件超过 1 MiB", file=str(path))
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError) as exc:
        raise ConfigurationError("PDK 登记文件不是 UTF-8 JSON", file=str(path)) from exc
    if not isinstance(payload, dict) or pdk_id not in payload:
        raise ToolNotInstalledError("PDK 未在服务端登记", pdk_id=pdk_id)
    try:
        config = PDKConfig.model_validate(payload[pdk_id])
    except ValidationError as exc:
        raise ConfigurationError("PDK 配置未通过结构校验", pdk_id=pdk_id) from exc
    if config.pdk != pdk_id:
        raise ConfigurationError("PDK 配置 ID 与登记键不一致", pdk_id=pdk_id)
    return config


def materialize_candidate(
    store: ArtifactStore, directory: Path, design: str, ref: ArtifactRef
) -> Path:
    """把 RTL Artifact 落到 scratch；同名同内容复用，冲突即拒绝覆盖。"""
    if ref.kind is not ArtifactKind.RTL or ref.filename != f"{design}.sv":
        raise ConfigurationError(
            "候选必须是 <design>.sv 的 RTL Artifact", filename=ref.filename,
            kind=ref.kind.value,
        )
    data = store.read_bytes(ref)
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / f"{design}_{ref.checksum.split(':', 1)[1][:16]}.sv"
    try:
        with target.open("xb") as stream:
            stream.write(data)
    except FileExistsError:
        if target.read_bytes() != data:
            raise ArtifactIntegrityError(
                "候选文件名冲突且内容不同，拒绝覆盖", path=str(target)
            ) from None
    return target


def _blocked(stage: EdaStageName, code: str, message: str, **detail: object) -> EdaOutcome:
    return EdaOutcome(
        stage=stage,
        status="BLOCKED",
        reason_code=code,
        artifacts=(),
        evidence=None,
        detail={"message": message, **detail},
    )


class EdaStagesV2:
    """面向 v2 阶段的 EDA 门面；不改变任何工具适配器的判定口径。"""

    def __init__(
        self,
        *,
        run_id: str,
        executor: ProcessExecutor,
        store: ArtifactStore,
        root: Path,
        candidates_dir: Path,
        profile: DesignProfile,
        options: WorkflowOptionsV2,
        simulation: CoverageSimulation,
        env: Mapping[str, str],
        trusted: bool = False,
        sby: SbyRunner | None = None,
        yosys: YosysRunner | None = None,
        openroad: OpenROADRunner | None = None,
    ) -> None:
        self.run_id = run_id
        self.executor = executor
        self.store = store
        self.root = root.resolve()
        self.candidates_dir = candidates_dir
        self.profile = profile
        self.options = options
        self.simulation = simulation
        self.env = dict(env)
        self.trusted = trusted
        self.sby = sby or SbyRunner(executor, store)
        self.yosys = yosys or YosysRunner(executor, store)
        self.openroad = openroad or OpenROADRunner(executor, store)

    # ------------------------------------------------------------------ 计划

    def stages(self) -> tuple[EdaStageName, ...]:
        required = set(self.options.required_stages())
        return tuple(stage for stage in EDA_STAGES if stage in required)

    # ------------------------------------------------------------------ 覆盖率

    def coverage(self, rtl: ArtifactRef) -> EdaOutcome:
        try:
            path = materialize_candidate(
                self.store, self.candidates_dir, self.profile.design, rtl
            )
            outcome = self.simulation.coverage(run_id=self.run_id, rtl_path=path)
        except ChipDesignError as exc:
            return self._failure("coverage", exc)
        status: EdaStatus = "PASSED" if outcome.passed else "FAILED"
        return EdaOutcome(
            stage="coverage",
            status=status,
            reason_code=None if outcome.passed else "COVERAGE_SIMULATION_FAILED",
            artifacts=outcome.artifacts,
            evidence=outcome.evidence,
            detail={
                "line_hit": outcome.report.line.hit,
                "line_total": outcome.report.line.total,
                "toggle_hit": outcome.report.toggle.hit,
                "toggle_total": outcome.report.toggle.total,
                "tests": outcome.evidence.tests,
                "failures": outcome.evidence.failures,
            },
        )

    # ------------------------------------------------------------------ 形式

    def formal(self, rtl: ArtifactRef) -> EdaOutcome:
        tasks = tuple(self.options.formal_tasks)
        if not tasks:
            return _blocked("formal", "FORMAL_NO_TASKS", "请求没有登记形式任务", tasks=[])
        try:
            environment = formal_environment_from_env(self.env, self.root)
            if environment is None:
                return EdaOutcome(
                    stage="formal",
                    status="NOT_INSTALLED",
                    reason_code="FORMAL_ENVIRONMENT_MISSING",
                    artifacts=(),
                    evidence=None,
                    detail={
                        "message": f"{ENV_FORMAL_ENVIRONMENT} 未配置；不启动 SBY",
                        "tasks": list(tasks),
                    },
                )
            reports: list[FormalReport] = []
            evidence: list[FormalTaskEvidenceV2] = []
            artifacts: list[ArtifactRef] = []
            for task in tasks:
                report = self.sby.run(
                    task,
                    run_id=self.run_id,
                    environment=environment,
                    untrusted=not self.trusted,
                    rtl=rtl,
                )
                if report.rtl is None or report.rtl.checksum != rtl.checksum:
                    raise ConfigurationError(
                        "形式报告未绑定请求候选 RTL", task=task,
                        expected=rtl.checksum,
                        actual=None if report.rtl is None else report.rtl.checksum,
                    )
                report_ref = self.store.put_json(
                    run_id=self.run_id,
                    name=f"{self.profile.design}_v2_formal_{task}",
                    payload=report.model_dump(mode="json"),
                    kind=ArtifactKind.REPORT,
                    filename=f"{task}_report.json",
                )
                reports.append(report)
                evidence.append(
                    FormalTaskEvidenceV2(
                        task=task,
                        mode=report.mode,
                        depth=report.depth,
                        tool_status=report.tool_status,
                        status=report.status,
                        rtl=report.rtl,
                        report=report_ref,
                        status_file=report.status_artifact,
                        archive=report.archive_artifact,
                        assertion_check=report.assertion_check_artifact,
                        engine_logs=report.engine_log_artifacts,
                        traces=report.trace_artifacts,
                        assertions=report.assertion_count,
                        covers=report.cover_count,
                    )
                )
                artifacts.extend(self._formal_refs(report, report_ref))
            isolations = {report.isolation for report in reports}
            if len(isolations) != 1:
                raise ConfigurationError("形式任务隔离环境不一致", isolations=sorted(isolations))
            environment_ref = next(
                (report.environment_artifact for report in reports
                 if report.environment_artifact is not None),
                None,
            )
            formal = FormalEvidenceV2(
                isolation=reports[0].isolation,
                environment=environment_ref,
                tasks=tuple(evidence),
            )
            status, code = self._formal_status(formal)
            return EdaOutcome(
                stage="formal",
                status=status,
                reason_code=code,
                artifacts=tuple(artifacts),
                evidence=formal,
                detail={
                    "tasks": list(tasks),
                    "passed_tasks": [
                        task.task for task in formal.tasks if task.status == "PASS"
                    ],
                    "archive_complete": all(report.archive_complete for report in reports),
                },
            )
        except ChipDesignError as exc:
            return self._failure("formal", exc)

    @staticmethod
    def _formal_status(formal: FormalEvidenceV2) -> tuple[EdaStatus, str | None]:
        tool = {task.tool_status for task in formal.tasks}
        if ToolStatus.LICENSE_UNAVAILABLE in tool:
            return "LICENSE_UNAVAILABLE", "FORMAL_LICENSE_UNAVAILABLE"
        if ToolStatus.NOT_INSTALLED in tool:
            return "NOT_INSTALLED", "FORMAL_NOT_INSTALLED"
        if ToolStatus.UNSUPPORTED in tool:
            return "UNSUPPORTED", "FORMAL_UNSUPPORTED"
        if ToolStatus.ERROR in tool:
            return "ERROR", "FORMAL_ERROR"
        statuses = {task.status for task in formal.tasks}
        if "ERROR" in statuses:
            return "ERROR", "FORMAL_ERROR"
        if "FAIL" in statuses:
            return "FAILED", "FORMAL_FAILED"
        if "UNKNOWN" in statuses or None in statuses:
            return "BLOCKED", "FORMAL_UNKNOWN"
        return "PASSED", None

    @staticmethod
    def _formal_refs(report: FormalReport, report_ref: ArtifactRef) -> list[ArtifactRef]:
        refs: list[ArtifactRef] = [report_ref]
        for ref in (
            report.rtl,
            report.status_artifact,
            report.log_artifact,
            report.archive_artifact,
            report.environment_artifact,
            report.execution_artifact,
            report.assertion_check_artifact,
        ):
            if ref is not None:
                refs.append(ref)
        refs.extend(report.input_artifacts)
        refs.extend(report.engine_log_artifacts)
        refs.extend(report.trace_artifacts)
        return refs

    # ------------------------------------------------------------------ 综合

    def synth(self, rtl: ArtifactRef) -> EdaOutcome:
        try:
            path = materialize_candidate(
                self.store, self.candidates_dir, self.profile.design, rtl
            )
            liberty = self._liberty()
            report = self.yosys.run(
                top=self.profile.top,
                rtl=[path],
                liberty=liberty,
                untrusted=not self.trusted,
            )
            report_ref = self.store.put_json(
                run_id=self.run_id,
                name=f"{self.profile.design}_v2_synth",
                payload=report.model_dump(mode="json"),
                kind=ArtifactKind.REPORT,
                filename="synth_report.json",
            )
            try:
                evidence = SynthEvidenceV2(
                    tool=report.tool,
                    top=report.top,
                    tool_status=report.status,
                    isolation=report.isolation,
                    cells=report.cells,
                    cell_types=report.cell_types,
                    area=report.area,
                    area_unit=report.area_unit,
                    liberty=report.liberty,
                    netlist=report.artifacts.get("netlist.json"),
                    netlist_verilog=report.artifacts.get("netlist.v"),
                    report=report_ref,
                    environment=report.artifacts.get("environment"),
                )
            except ValidationError as exc:
                raise ConfigurationError("综合报告未通过证据校验", detail=str(exc)) from exc
            status, code = self._map_status("synth", report.status)
            artifacts = [report_ref, *report.artifacts.values()]
            return EdaOutcome(
                stage="synth",
                status=status,
                reason_code=code,
                artifacts=tuple(artifacts[:64]),
                evidence=evidence,
                detail={
                    "cells": report.cells,
                    "area": report.area,
                    "area_unit": report.area_unit,
                    "mapped": report.liberty is not None,
                },
                raw=report,
            )
        except ChipDesignError as exc:
            return self._failure("synth", exc)

    def _liberty(self) -> Path | None:
        if self.options.pdk_id is None:
            # 未选择 PDK 时综合只做通用 cell 统计，不产生面积结论。
            return None
        return pdk_inputs(self._pdk_config(), root=self._pdk_root())["cells.lib"]

    def _pdk_root(self) -> Path:
        value = (self.env.get(ENV_PDK_ROOT) or "").strip()
        if not value:
            raise ToolNotInstalledError("PDK_ROOT 未配置")
        return Path(value).expanduser().resolve()

    def _pdk_config(self) -> PDKConfig:
        pdk_id = self.options.pdk_id
        if pdk_id is None:
            raise ConfigurationError("未选择 PDK ID")
        return pdk_config_from_env(self.env, self.root, pdk_id)

    # ------------------------------------------------------------------ 电路图

    def schematic(self, synthesis: SynthReport) -> EdaOutcome:
        if synthesis.status != "OK":
            return _blocked(
                "schematic", "SYNTH_NOT_PASSED", "综合未成功，不渲染电路图",
                synth_status=synthesis.status,
            )
        netlist = synthesis.artifacts.get("netlist.json")
        if netlist is None:
            return _blocked("schematic", "SYNTH_NETLIST_MISSING", "综合产物缺少 JSON 网表")
        try:
            report = export_schematic(
                self.executor, self.store, netlist=netlist, untrusted=not self.trusted
            )
            report_ref = self.store.put_json(
                run_id=self.run_id,
                name=f"{self.profile.design}_v2_schematic",
                payload=report.model_dump(mode="json"),
                kind=ArtifactKind.REPORT,
                filename="schematic_report.json",
            )
            if report.status != "OK":
                status = {
                    "TOO_LARGE": "UNSUPPORTED",
                }.get(report.status, _TOOL_STATUS.get(report.status, "ERROR"))
                return EdaOutcome(
                    stage="schematic",
                    status=status,  # type: ignore[arg-type]
                    reason_code=f"SCHEMATIC_{report.status}",
                    artifacts=tuple([report_ref, *report.artifacts.values()]),
                    evidence=None,
                    detail={"message": report.reason, "cells": report.cells},
                )
            svg = report.artifacts.get("svg")
            if svg is None:
                raise ConfigurationError("电路图成功但缺少 SVG Artifact")
            try:
                evidence = SchematicEvidenceV2(
                    isolation=report.isolation,
                    cells=report.cells,
                    connection_bits=report.connection_bits,
                    svg=svg,
                    netlist=netlist,
                    execution=report.artifacts.get("execution"),
                    report=report_ref,
                )
            except ValidationError as exc:
                raise ConfigurationError("电路图报告未通过证据校验", detail=str(exc)) from exc
            return EdaOutcome(
                stage="schematic",
                status="PASSED",
                reason_code=None,
                artifacts=tuple([report_ref, *report.artifacts.values()]),
                evidence=evidence,
                detail={"cells": report.cells, "connection_bits": report.connection_bits},
            )
        except ChipDesignError as exc:
            return self._failure("schematic", exc)

    # ------------------------------------------------------------------ 后端

    def backend(self, synthesis: SynthReport) -> EdaOutcome:
        if synthesis.status != "OK":
            return _blocked(
                "backend", "SYNTH_NOT_PASSED", "综合未成功，不启动后端",
                synth_status=synthesis.status,
            )
        if len(self.profile.clocks) != 1:
            # 不替用户挑时钟；多时钟后端留待后续显式约束。
            return _blocked(
                "backend", "MULTI_CLOCK_UNSUPPORTED", "多时钟设计不做单时钟后端",
                clocks=[domain.clock for domain in self.profile.clocks],
            )
        try:
            config = self._pdk_config()
            if config.pdk != self.options.pdk_id:
                return _blocked(
                    "backend", "PDK_MISMATCH", "登记 PDK 与请求 PDK 不一致",
                    pdk=config.pdk, requested=self.options.pdk_id,
                )
            report = self.openroad.run(
                synthesis=synthesis,
                pdk=config,
                clock=self.profile.clocks[0].clock,
                untrusted=not self.trusted,
                pdk_root=self._pdk_root(),
            )
            report_ref = self.store.put_json(
                run_id=self.run_id,
                name=f"{self.profile.design}_v2_backend",
                payload=report.model_dump(mode="json"),
                kind=ArtifactKind.REPORT,
                filename="backend_report.json",
            )
            try:
                evidence = BackendEvidenceV2(
                    pdk=config.pdk,
                    tool_status=report.status,
                    isolation=report.isolation,
                    flow_steps=report.flow_steps,
                    area_um2=report.area_um2,
                    wns_ns=report.wns_ns,
                    drc_violations=report.drc_violations,
                    report=report_ref,
                )
            except ValidationError as exc:
                raise ConfigurationError("后端报告未通过证据校验", detail=str(exc)) from exc
            status, code = self._map_status("backend", report.status)
            artifacts = [report_ref, *report.artifacts.values()]
            return EdaOutcome(
                stage="backend",
                status=status,
                reason_code=code,
                artifacts=tuple(artifacts[:64]),
                evidence=evidence,
                detail={
                    "pdk": config.pdk,
                    "flow_steps": list(report.flow_steps),
                    "area_um2": report.area_um2,
                    "wns_ns": report.wns_ns,
                    "drc_violations": report.drc_violations,
                    "signoff": report.signoff,
                },
            )
        except ChipDesignError as exc:
            return self._failure("backend", exc)

    # ------------------------------------------------------------------ 映射

    @staticmethod
    def _map_status(prefix: str, status: str) -> tuple[EdaStatus, str | None]:
        mapped = _TOOL_STATUS.get(status)
        if mapped is None:
            raise ConfigurationError("未登记的工具状态", status=status)
        return mapped, None if mapped == "PASSED" else f"{prefix.upper()}_{status}"

    @staticmethod
    def _failure(stage: EdaStageName, exc: ChipDesignError) -> EdaOutcome:
        if isinstance(exc, ToolNotInstalledError):
            status: EdaStatus = "NOT_INSTALLED"
        elif isinstance(exc, (UnsupportedToolError, IsolationUnavailableError)):
            status = "UNSUPPORTED"
        else:
            status = "ERROR"
        return EdaOutcome(
            stage=stage,
            status=status,
            reason_code=f"{stage.upper()}_{status}",
            artifacts=(),
            evidence=None,
            detail={
                "message": exc.message,
                "context": {key: str(item) for key, item in exc.context.items()},
            },
        )
