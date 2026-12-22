"""参数化 Yosys 综合；统计只读工具 stat 报告，演示级、非签核。"""
from __future__ import annotations

import json
import math
import re
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.errors import ConfigurationError, ToolNotInstalledError
from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind
from app.models.rtl_bundle import RTLBundle, logical_path
from app.runtime.process import ProcessExecutor
from app.runtime.workspace import RunWorkspace, repository_root
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.base import EDAAdapter
from app.tools.eda.evidence import (
    EDAStatus,
    ReportLine,
    artifact_file,
    exclusive_text,
    execution_artifact,
    identifier,
    line_evidence,
    require_isolation,
)
from app.tools.eda.probe import command_missing, probe_tool
from app.tools.eda.rtl_bundle import MaterializedBundle, materialize_bundle
from app.tools.eda.synthesis import SynthesisReport, SynthesisRequest, SynthesisTarget
from app.verification.packages.catalog import select_parameters


class SynthReport(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    signoff: Literal[False] = False
    simulation_pass: Literal[False] = False
    bundle_digest: str | None = None
    verification_package: str = "legacy"
    parameters: dict[str, int] | None = None
    status: EDAStatus
    run_id: str
    top: str
    tool: str
    isolation: str
    reason: str = ""
    cells: int | None = Field(default=None, ge=0)
    cell_types: dict[str, int] = Field(default_factory=dict)
    area: float | None = Field(default=None, ge=0)
    area_unit: str | None = None
    liberty: ArtifactRef | None = None
    evidence: dict[str, ReportLine] = Field(default_factory=dict)
    artifacts: dict[str, ArtifactRef] = Field(default_factory=dict)


AREA_COLUMN = re.compile(r"(?:-|[0-9][0-9.eE+-]*)")


def _stat_cell_row(tokens: Sequence[str]) -> tuple[str, int] | None:
    """stat 明细行：新版 `count area cell_type`，中间版 `count cell_type`，旧版 `cell_type count`。"""
    if (len(tokens) == 3 and tokens[0].isdigit() and AREA_COLUMN.fullmatch(tokens[1])
            and not tokens[2].isdigit()):
        return tokens[2], int(tokens[0])
    if len(tokens) == 2 and tokens[0].isdigit() and not tokens[1].isdigit():
        return tokens[1], int(tokens[0])
    if len(tokens) == 2 and not tokens[0].isdigit() and tokens[1].isdigit():
        return tokens[0], int(tokens[1])
    return None


def _stat_cells_row(tokens: Sequence[str]) -> tuple[int, bool] | None:
    """计数字行：`N cells` 或 `N area cells`；返回 (总数, 是否含面积列)。"""
    if len(tokens) not in {2, 3} or tokens[-1] != "cells" or not tokens[0].isdigit():
        return None
    if len(tokens) == 2:
        return int(tokens[0]), False
    return (int(tokens[0]), True) if AREA_COLUMN.fullmatch(tokens[1]) else None


def parse_stat(text: str, ref: ArtifactRef | None = None, *, top: str) -> dict:
    """只接收单个扁平 top 的 stat 输出，歧义与不完整统计一律拒绝。"""
    lines = text.splitlines()
    headers = [(i, re.fullmatch(r"\s*===\s+(.*?)\s+===\s*", line)) for i, line in enumerate(lines)]
    sections = [(i, m.group(1).lstrip("\\")) for i, m in headers if m]
    if len(sections) != 1 or sections[0][1] != top:
        raise ConfigurationError("stat 不是唯一的指定 top", top=top)
    counts: list[tuple[int, int]] = []
    area: float | None = None
    evidence: dict[str, ReportLine] = {}
    types: dict[str, int] = {}
    in_cells = False
    has_area_column = False
    for i in range(sections[0][0] + 1, len(lines)):
        line = lines[i]
        tokens = line.split()
        legacy = re.fullmatch(r"\s*Number of cells:\s*(\d+)\s*", line)
        counted = _stat_cells_row(tokens)
        if legacy or counted:
            counts.append((i, int(legacy.group(1)) if legacy else counted[0]))
            has_area_column = has_area_column or (counted is not None and counted[1])
            in_cells = True
            continue
        measured = re.search(r"Chip area for (?:top )?module\s+.*?:\s*([0-9.eE+-]+)", line)
        if measured:
            if area is not None:
                raise ConfigurationError("stat 面积存在多重取值")
            area = float(measured.group(1))
            if not math.isfinite(area) or area < 0:
                raise ConfigurationError("stat 面积不是非负有限数")
            if ref is not None:
                evidence["area"] = line_evidence(ref, lines, i)
            in_cells = False
        if in_cells:
            row = _stat_cell_row(tokens)
            if row is None:
                continue
            name, number = row
            name = name.removeprefix("\\")
            if not name or name in types:
                raise ConfigurationError("stat cell 类型为空或重复", cell=name)
            types[name] = number
            if ref is not None:
                evidence[f"cell_types.{name}"] = line_evidence(ref, lines, i)
    if len(counts) != 1 or sum(types.values()) != counts[0][1]:
        raise ConfigurationError("stat cell 总数与分类明细不一致")
    if has_area_column and area is None:
        raise ConfigurationError("stat 有面积列但没有模块面积行")
    if ref is not None:
        evidence["cells"] = line_evidence(ref, lines, counts[0][0])
    return dict(cells=counts[0][1], cell_types=types, area=area,
                area_unit="liberty_area_unit" if area is not None else None, evidence=evidence)


def _unique_json_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("JSON 网表对象含重复键")
        result[key] = value
    return result


def verify_synthesis_outputs(stat: str, netlist: bytes, *, top: str, stat_ref: ArtifactRef | None = None) -> dict:
    """同一 top 的 stat 与 write_json 必须逐 cell 类型一致，不从 stdout 或退出码推导指标。"""
    identifier(top)
    metrics = parse_stat(stat, stat_ref, top=top)
    try:
        raw = json.loads(netlist, object_pairs_hook=_unique_json_object)
        if not isinstance(raw, dict) or not isinstance(modules := raw.get("modules"), dict):
            raise ValueError("缺少模块表")
        if not isinstance(module := modules.get(top), dict) or not isinstance(cells := module.get("cells"), dict):
            raise ValueError("缺少指定 top 或 cell 表")
        netlist_types: Counter[str] = Counter()
        for cell in cells.values():
            if not isinstance(cell, dict) or not isinstance(cell_type := cell.get("type"), str):
                raise ValueError("缺少 cell 类型")
            name = cell_type.removeprefix("\\")
            if not name:
                raise ValueError("cell 类型为空")
            netlist_types[name] += 1
    except (ValueError, RecursionError) as exc:
        raise ConfigurationError("无有效的原生 JSON 网表", top=top) from exc
    if dict(netlist_types) != metrics["cell_types"] or len(cells) != metrics["cells"]:
        raise ConfigurationError("stat 与 write_json 的 cell 分类或数量不一致")
    return metrics


def render_synth_script(top: str, sources: Sequence[str], *, mapped: bool = False,
                        bundle: MaterializedBundle | None = None) -> str:
    identifier(top)
    if bundle is None:
        if not sources or any(not re.fullmatch(r"source_\d+\.sv", name) for name in sources):
            raise ConfigurationError("综合脚本仅接受已暂存的 RTL 文件名")
        read_rtl = "read_verilog -sv " + " ".join(sources)
    else:
        if top != bundle.bundle.top or not sources:
            raise ConfigurationError("综合工程top或sources缺失")
        for name in sources:
            logical_path(name)
        include_dirs = [path.relative_to(bundle.root.parent.parent).as_posix()
                        for path in bundle.include_dirs]
        read_rtl = "read_verilog -sv " + " ".join(f"-I{path}" for path in include_dirs)
        read_rtl += " " + " ".join(sources)
        if bundle.bundle.parameters:
            read_rtl += "\nhierarchy -top " + top + " " + " ".join(
                f"-chparam {key} {value}" for key, value in sorted(bundle.bundle.parameters.items())
            )
    template = (repository_root() / "examples/fifo/backend/synth.ys").read_text("utf-8")
    replacements = {
        "@READ_LIB@": "read_liberty -lib cells.lib" if mapped else "",
        "@READ_RTL@": read_rtl, "@TOP@": top,
        "@TECHMAP@": (
            "dfflibmap -liberty cells.lib\nabc -liberty cells.lib\nclean" if mapped else ""
        ),
        "@STAT_LIB@": "-liberty cells.lib" if mapped else "",
    }
    for old, new in replacements.items():
        template = template.replace(old, new)
    if re.search(r"@[A-Z_]+@", template):
        raise ConfigurationError("综合配方含未替换标记")
    return template


class YosysRunner:
    def __init__(self, executor: ProcessExecutor, store: ArtifactStore) -> None:
        self.executor, self.store = executor, store

    def run(self, *, top: str, rtl: Sequence[Path] = (), liberty: Path | None = None,
            tool: Literal["yosys", "yowasp"] = "yosys", untrusted: bool = True,
            bundle: RTLBundle | None = None, verification_package: str = "legacy") -> SynthReport:
        identifier(top)
        require_isolation(self.executor, untrusted=untrusted)
        if tool not in {"yosys", "yowasp"} or (bundle is None and not rtl) or len(rtl) > 32:
            raise ConfigurationError("综合工具或 RTL 数量不合法")
        if bundle is not None:
            if bundle.top != top or rtl:
                raise ConfigurationError("工程top不匹配或同时提交两种RTL输入")
            select_parameters(top, verification_package, bundle.parameters)
        workspace = RunWorkspace.create("synthesis")
        refs: dict[str, ArtifactRef] = {}
        metrics: dict = {}
        status: EDAStatus = "ERROR"
        reason = ""
        with workspace.active():
            executor = self.executor.for_workspace(workspace.path)
            materialized = None
            staged_sources = []
            if bundle is not None:
                materialized = materialize_bundle(self.store, workspace.path / "rtl", bundle)
                staged_sources = [path.relative_to(workspace.path).as_posix()
                                  for path in materialized.sources]
                refs["bundle_manifest"] = self.store.put_json(
                    run_id=workspace.run_id, name="bundle_manifest",
                    payload=bundle.model_dump(mode="json"), kind=ArtifactKind.REPORT,
                )
                for index, item in enumerate(bundle.files):
                    refs[f"rtl_{index}"] = item.artifact
            for index, source in enumerate(rtl):
                if not source.is_file() or not 0 < source.stat().st_size <= 16 * 1024**2:
                    raise ConfigurationError("RTL 缺失或超过限额", file=str(source))
                target = workspace.path / f"source_{index}.sv"
                with target.open("xb") as handle:
                    handle.write(source.read_bytes())
                staged_sources.append(target.name)
                refs[f"rtl_{index}"] = artifact_file(self.store, workspace.run_id, workspace.path,
                                                      target.name, kind=ArtifactKind.RTL)
            if liberty is not None:
                if not liberty.is_file() or not 0 < liberty.stat().st_size <= 256 * 1024**2:
                    raise ConfigurationError("Liberty 缺失或超过限额")
                with (workspace.path / "cells.lib").open("xb") as handle:
                    handle.write(liberty.read_bytes())
                refs["liberty"] = artifact_file(
                    self.store, workspace.run_id, workspace.path, "cells.lib"
                )
            exclusive_text(workspace.path / "synth.ys", render_synth_script(
                top, staged_sources, mapped=liberty is not None, bundle=materialized))
            refs["script"] = artifact_file(
                self.store, workspace.run_id, workspace.path, "synth.ys"
            )
            probe = probe_tool(executor, tool)
            refs["environment"] = self.store.put_json(run_id=workspace.run_id, name="environment",
                payload=probe.model_dump(mode="json"), kind=ArtifactKind.ENVIRONMENT)
            if probe.status != "OK":
                status, reason = probe.status, probe.reason
            else:
                try:
                    result = executor.run(f"{tool}.synth", positionals=("synth.ys",))
                except ToolNotInstalledError as exc:
                    status, reason = "NOT_INSTALLED", exc.message
                else:
                    refs["execution"] = execution_artifact(self.store, workspace.run_id, result)
                    for name in ("yosys.log", "stat.rpt", "netlist.v", "netlist.json"):
                        path = workspace.path / name
                        if path.is_file() and path.stat().st_size:
                            refs[name] = artifact_file(
                                self.store, workspace.run_id, workspace.path, name
                            )
                    if result.timed_out:
                        status, reason = "TIMEOUT", "综合超过时限"
                    elif command_missing(result):
                        status, reason = "NOT_INSTALLED", "执行环境缺少综合工具"
                    elif result.exit_code != 0:
                        status = "UNSUPPORTED"
                        reason = "Yosys 拒绝输入或工具/Liberty 组合；原始日志已保留"
                    else:
                        try:
                            required = {"yosys.log", "stat.rpt", "netlist.v", "netlist.json"}
                            if not required.issubset(refs):
                                raise ConfigurationError("综合产物不完整")
                            metrics = verify_synthesis_outputs(
                                self.store.read_text(refs["stat.rpt"]), self.store.read_bytes(refs["netlist.json"]),
                                top=top, stat_ref=refs["stat.rpt"],
                            )
                            status = "OK"
                        except (ConfigurationError, ValueError, TypeError, KeyError) as exc:
                            status, reason, metrics = "ERROR", str(exc), {}
        report = SynthReport(status=status, run_id=workspace.run_id, top=top, tool=tool,
            isolation="docker" if self.executor.sandboxed else "none", reason=reason,
            liberty=refs.get("liberty"), artifacts=refs,
            bundle_digest=bundle.digest if bundle is not None else None,
            verification_package=verification_package,
            parameters=None if bundle is None else bundle.parameters, **metrics)
        self.store.put_json(
            run_id=workspace.run_id, name="synth_report", payload=report.model_dump(mode="json")
        )
        return report


# ---------------------------------------------------------------------------
# FPGA 综合脚本生成
# ---------------------------------------------------------------------------

_FPGA_FAMILIES: dict[str, str] = {
    "xc7": "synth_xilinx -top {top} -edif {top}.edif",
    "xcu": "synth_xilinx -top {top} -edif {top}.edif",
    "ice40": "synth_ice40 -top {top} -blif {top}.blif",
    "ecp5": "synth_ecp5 -top {top} -json {top}.json",
    "generic": "synth -top {top}",
}


def _detect_fpga_family(part_number: str | None) -> str:
    """从器件型号推断 FPGA 系列。"""
    if not part_number:
        return "generic"
    pn = part_number.lower()
    if pn.startswith(("xc7a", "xc7k", "xc7v", "xc7z", "xc7s")):
        return "xc7"
    if pn.startswith(("xcu", "xcku", "xcvu", "xczu")):
        return "xcu"
    if pn.startswith(("ice40", "hx", "lp", "u")):
        return "ice40"
    if pn.startswith(("ecp5", "lfe5")):
        return "ecp5"
    return "generic"


def render_fpga_synth_script(
    top: str,
    sources: Sequence[str],
    *,
    part_number: str | None = None,
    bundle: MaterializedBundle | None = None,
) -> str:
    """生成 FPGA 综合脚本（无 Liberty 依赖，输出 EDIF/BLIF/JSON）。"""
    identifier(top)
    family = _detect_fpga_family(part_number)
    synth_cmd = _FPGA_FAMILIES[family].format(top=top)
    if bundle is None:
        if not sources or any(not re.fullmatch(r"source_\d+\.sv", name) for name in sources):
            raise ConfigurationError("综合脚本仅接受已暂存的 RTL 文件名")
        read_rtl = "read_verilog -sv " + " ".join(sources)
    else:
        if top != bundle.bundle.top or not sources:
            raise ConfigurationError("综合工程top或sources缺失")
        for name in sources:
            logical_path(name)
        include_dirs = [
            path.relative_to(bundle.root.parent.parent).as_posix()
            for path in bundle.include_dirs
        ]
        read_rtl = "read_verilog -sv " + " ".join(f"-I{path}" for path in include_dirs)
        read_rtl += " " + " ".join(sources)
        if bundle.bundle.parameters:
            read_rtl += "\nhierarchy -top " + top + " " + " ".join(
                f"-chparam {key} {value}" for key, value in sorted(bundle.bundle.parameters.items())
            )
    lines = [
        f"# FPGA synthesis script — family={family} part={part_number or 'unspecified'}",
        read_rtl,
        "proc",
        "opt",
        "memory -nomap",
        "opt_clean",
        synth_cmd,
    ]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# YosysSynthesisAdapter — 统一适配器接口（继承 EDAAdapter）
# ---------------------------------------------------------------------------


class YosysSynthesisAdapter(EDAAdapter):
    """Yosys 综合适配器：同时支持 ASIC（需 Liberty）和 FPGA（需器件型号）。

    继承 EDAAdapter 获得统一的 probe() / describe() 接口。
    synthesize() 内部复用现有 YosysRunner 的解析逻辑。
    """

    tool = "yosys"
    version_command = "yosys.version"

    def describe(self) -> str:
        return "Yosys Open Synthesis — ASIC (Liberty) and FPGA (part constraints)"

    def synthesize(
        self,
        request: SynthesisRequest,
        *,
        store: ArtifactStore,
        executor: ProcessExecutor,
    ) -> SynthesisReport:
        """执行综合，返回统一的 SynthesisReport。"""
        runner = YosysRunner(executor, store)
        target = request.target

        # ASIC 综合需要 Liberty
        liberty_path = None
        if target == SynthesisTarget.ASIC and request.liberty is None:
            return SynthesisReport(
                status="ERROR",
                run_id=request.run_id,
                top=request.top_module,
                tool=self.tool,
                target=target,
                isolation="docker" if executor.sandboxed else "none",
                reason="ASIC synthesis requires a Liberty library",
            )
        # 注意：Liberty 尚未从 ArtifactStore 取出并写入临时文件，
        # 因此 liberty_path 仍为 None（ASIC 真实综合路径待补）。

        # FPGA 综合需要器件型号
        if target == SynthesisTarget.FPGA and not request.part_number:
            return SynthesisReport(
                status="ERROR",
                run_id=request.run_id,
                top=request.top_module,
                tool=self.tool,
                target=target,
                isolation="docker" if executor.sandboxed else "none",
                reason="FPGA synthesis requires a part number",
            )

        # 调用现有 YosysRunner（ASIC 路径）
        if target == SynthesisTarget.ASIC:
            old_report = runner.run(
                top=request.top_module,
                liberty=liberty_path,
                bundle=request.bundle,
                verification_package=request.verification_package,
            )
            return _convert_to_synthesis_report(old_report, target)

        # FPGA 路径：使用 FPGA 脚本
        return self._run_fpga_synthesis(request, store, executor)

    def _run_fpga_synthesis(
        self,
        request: SynthesisRequest,
        store: ArtifactStore,
        executor: ProcessExecutor,
    ) -> SynthesisReport:
        """FPGA 综合执行路径。"""
        require_isolation(executor, untrusted=True)
        workspace = RunWorkspace.create("synthesis-fpga")
        refs: dict[str, ArtifactRef] = {}
        status: EDAStatus = "ERROR"
        reason = ""

        with workspace.active():
            ws_executor = executor.for_workspace(workspace.path)
            materialized = materialize_bundle(store, workspace.path / "rtl", request.bundle)
            staged_sources = [
                path.relative_to(workspace.path).as_posix()
                for path in materialized.sources
            ]
            refs["bundle_manifest"] = store.put_json(
                run_id=workspace.run_id,
                name="bundle_manifest",
                payload=request.bundle.model_dump(mode="json"),
                kind=ArtifactKind.REPORT,
            )
            for index, item in enumerate(request.bundle.files):
                refs[f"rtl_{index}"] = item.artifact

            script = render_fpga_synth_script(
                request.top_module,
                staged_sources,
                part_number=request.part_number,
                bundle=materialized,
            )
            exclusive_text(workspace.path / "synth_fpga.ys", script)
            refs["script"] = artifact_file(store, workspace.run_id, workspace.path, "synth_fpga.ys")

            probe = probe_tool(ws_executor, self.tool)
            refs["environment"] = store.put_json(
                run_id=workspace.run_id,
                name="environment",
                payload=probe.model_dump(mode="json"),
                kind=ArtifactKind.ENVIRONMENT,
            )
            if probe.status != "OK":
                status = probe.status
                reason = probe.reason
            else:
                try:
                    result = ws_executor.run("yosys.synth", positionals=("synth_fpga.ys",))
                except ToolNotInstalledError as exc:
                    status, reason = "NOT_INSTALLED", exc.message
                else:
                    refs["execution"] = execution_artifact(store, workspace.run_id, result)
                    for name in ("yosys.log",):
                        path = workspace.path / name
                        if path.is_file() and path.stat().st_size:
                            refs[name] = artifact_file(store, workspace.run_id, workspace.path, name)
                    if result.timed_out:
                        status, reason = "TIMEOUT", "FPGA synthesis timed out"
                    elif command_missing(result):
                        status, reason = "NOT_INSTALLED", "Execution environment missing yosys"
                    elif result.exit_code != 0:
                        status = "UNSUPPORTED"
                        reason = "Yosys rejected the FPGA synthesis input"
                    else:
                        status = "OK"

        return SynthesisReport(
            status=status,
            run_id=workspace.run_id,
            top=request.top_module,
            tool=self.tool,
            target=SynthesisTarget.FPGA,
            isolation="docker" if executor.sandboxed else "none",
            reason=reason,
            part_number=request.part_number,
            evidence={},
            artifacts=refs,
            bundle_digest=request.bundle.digest,
            verification_package=request.verification_package,
            parameters=request.bundle.parameters,
        )


def _convert_to_synthesis_report(
    old: SynthReport,
    target: SynthesisTarget,
) -> SynthesisReport:
    """将旧版 SynthReport 转换为统一的 SynthesisReport。"""
    return SynthesisReport(
        status=old.status,
        run_id=old.run_id,
        top=old.top,
        tool=old.tool,
        target=target,
        isolation=old.isolation,
        reason=old.reason,
        cells=old.cells,
        cell_types=old.cell_types,
        area=old.area,
        area_unit=old.area_unit,
        liberty=old.liberty,
        evidence=old.evidence,
        artifacts=old.artifacts,
        bundle_digest=old.bundle_digest,
        verification_package=old.verification_package,
        parameters=old.parameters,
    )
