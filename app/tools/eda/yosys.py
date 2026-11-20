"""参数化 Yosys 综合；统计只读工具 stat 报告，演示级、非签核。"""
from __future__ import annotations

import json
import math
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.errors import ConfigurationError, ToolNotInstalledError
from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind
from app.runtime.process import ProcessExecutor
from app.runtime.workspace import RunWorkspace, repository_root
from app.storage.artifact_store import ArtifactStore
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


class SynthReport(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    signoff: Literal[False] = False
    simulation_pass: Literal[False] = False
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


def parse_stat(text: str, ref: ArtifactRef, *, top: str) -> dict:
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
    for i in range(sections[0][0] + 1, len(lines)):
        line = lines[i]
        count = re.fullmatch(r"\s*(?:Number of cells:\s*(\d+)|(\d+)\s+cells)\s*", line)
        if count:
            counts.append((i, int(count.group(1) or count.group(2))))
            in_cells = True
            continue
        measured = re.search(r"Chip area for (?:top )?module\s+.*?:\s*([0-9.eE+-]+)", line)
        if measured:
            if area is not None:
                raise ConfigurationError("stat 面积存在多重取值")
            area = float(measured.group(1))
            if not math.isfinite(area) or area < 0:
                raise ConfigurationError("stat 面积不是非负有限数")
            evidence["area"] = line_evidence(ref, lines, i)
            in_cells = False
        if in_cells:
            old = re.fullmatch(r"\s+(\S+)\s+(\d+)\s*", line)
            new = re.fullmatch(r"\s+(\d+)\s+(\S+)\s*", line)
            if old and not old.group(1).isdigit():
                name, number = old.group(1), int(old.group(2))
            elif new:
                name, number = new.group(2), int(new.group(1))
            else:
                continue
            if name in types:
                raise ConfigurationError("stat cell 类型重复", cell=name)
            types[name] = number
            evidence[f"cell_types.{name}"] = line_evidence(ref, lines, i)
    if len(counts) != 1 or sum(types.values()) != counts[0][1]:
        raise ConfigurationError("stat cell 总数与分类明细不一致")
    evidence["cells"] = line_evidence(ref, lines, counts[0][0])
    return dict(cells=counts[0][1], cell_types=types, area=area,
                area_unit="liberty_area_unit" if area is not None else None, evidence=evidence)


def render_synth_script(top: str, sources: Sequence[str], *, mapped: bool = False) -> str:
    identifier(top)
    if not sources or any(not re.fullmatch(r"source_\d+\.sv", name) for name in sources):
        raise ConfigurationError("综合脚本仅接受已暂存的 RTL 文件名")
    template = (repository_root() / "examples/fifo/backend/synth.ys").read_text("utf-8")
    replacements = {
        "@READ_LIB@": "read_liberty -lib cells.lib" if mapped else "",
        "@READ_RTL@":  "read_verilog -sv " + " ".join(sources), "@TOP@": top,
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

    def run(self, *, top: str, rtl: Sequence[Path], liberty: Path | None = None,
            tool: Literal["yosys", "yowasp"] = "yosys", untrusted: bool = True) -> SynthReport:
        identifier(top)
        require_isolation(self.executor, untrusted=untrusted)
        if tool not in {"yosys", "yowasp"} or not rtl or len(rtl) > 32:
            raise ConfigurationError("综合工具或 RTL 数量不合法")
        workspace = RunWorkspace.create("synthesis")
        refs: dict[str, ArtifactRef] = {}
        metrics: dict = {}
        status: EDAStatus = "ERROR"
        reason = ""
        with workspace.active():
            executor = self.executor.for_workspace(workspace.path)
            for index, source in enumerate(rtl):
                if not source.is_file() or not 0 < source.stat().st_size <= 16 * 1024**2:
                    raise ConfigurationError("RTL 缺失或超过限额", file=str(source))
                target = workspace.path / f"source_{index}.sv"
                with target.open("xb") as handle:
                    handle.write(source.read_bytes())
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
                top, [f"source_{i}.sv" for i in range(len(rtl))], mapped=liberty is not None))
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
                            netlist = json.loads(self.store.read_text(refs["netlist.json"]))
                            if top not in netlist.get("modules", {}):
                                raise ConfigurationError("JSON 网表缺少指定 top")
                            metrics = parse_stat(
                                self.store.read_text(refs["stat.rpt"]), refs["stat.rpt"], top=top
                            )
                            if len(netlist["modules"][top].get("cells", {})) != metrics["cells"]:
                                raise ConfigurationError("stat 与 write_json 的 cell 数不一致")
                            status = "OK"
                        except (ConfigurationError, ValueError, TypeError, KeyError) as exc:
                            status, reason, metrics = "ERROR", str(exc), {}
        report = SynthReport(status=status, run_id=workspace.run_id, top=top, tool=tool,
            isolation="docker" if self.executor.sandboxed else "none", reason=reason,
            liberty=refs.get("liberty"), artifacts=refs, **metrics)
        self.store.put_json(
            run_id=workspace.run_id, name="synth_report", payload=report.model_dump(mode="json")
        )
        return report
