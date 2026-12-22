"""演示级 OpenROAD/KLayout 后端；不改 PDK，不把完成标记冒充签核。"""
from __future__ import annotations

import json
import math
import os
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.errors import ConfigurationError, ToolNotInstalledError
from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind
from app.runtime.process import ProcessExecutor
from app.runtime.workspace import RunWorkspace, repository_root, require_space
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
from app.tools.eda.yosys import SynthReport

TOKEN = r"^[A-Za-z_][A-Za-z0-9_.-]*$"
STEPS = ("floorplan", "place", "cts", "route", "def", "reports", "gds")


class PDKConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)
    pdk: str = Field(pattern=TOKEN)
    liberty: str
    tech_lef: str
    cell_lefs: tuple[str, ...] = Field(min_length=1, max_length=32)
    gds: tuple[str, ...] = Field(min_length=1, max_length=64)
    layer_map: str
    site: str = Field(pattern=TOKEN)
    clock_buffer: str = Field(pattern=TOKEN)
    clock_buffers: tuple[str, ...] = Field(min_length=1, max_length=16)
    signal_layers: str = Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]*-[A-Za-z_][A-Za-z0-9_]*$")
    clock_layers: str = Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]*-[A-Za-z_][A-Za-z0-9_]*$")
    pin_h_layer: str = Field(pattern=TOKEN)
    pin_v_layer: str = Field(pattern=TOKEN)
    signal_rc_layer: str = Field(pattern=TOKEN)
    clock_rc_layer: str = Field(pattern=TOKEN)
    power_net: str = Field(pattern=TOKEN)
    ground_net: str = Field(pattern=TOKEN)
    power_pin: str = Field(pattern=TOKEN)
    ground_pin: str = Field(pattern=TOKEN)


class BackendReport(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)
    signoff: Literal[False] = False
    simulation_pass: Literal[False] = False
    status: EDAStatus
    run_id: str
    isolation: str
    reason: str = ""
    pdk: str | None = None
    flow_steps: tuple[str, ...] = ()
    area_um2: float | None = Field(default=None, ge=0)
    wns_ns: float | None = None
    drc_violations: int | None = Field(default=None, ge=0)
    drc_scope: Literal["detailed_router_only"] = "detailed_router_only"
    timing_scope: Literal["single_corner_global_route_estimate"] = (
        "single_corner_global_route_estimate"
    )
    evidence: dict[str, ReportLine] = Field(default_factory=dict)
    artifacts: dict[str, ArtifactRef] = Field(default_factory=dict)


def pdk_inputs(config: PDKConfig, root: Path | None = None) -> dict[str, Path]:
    if root is None:
        value = os.environ.get("PDK_ROOT", "")
        if not value:
            raise ToolNotInstalledError("PDK_ROOT 未配置")
        root = Path(value)
    root = root.expanduser().resolve()
    if not root.is_dir():
        raise ToolNotInstalledError("PDK_ROOT 不存在")
    requested = {
        "cells.lib": config.liberty, "tech.lef": config.tech_lef, "layers.map": config.layer_map,
    }
    requested.update({f"cells_{i}.lef": name for i, name in enumerate(config.cell_lefs)})
    requested.update({f"cells_{i}.gds": name for i, name in enumerate(config.gds)})
    paths: dict[str, Path] = {}
    for target, relative in requested.items():
        path = (root / relative).resolve()
        if Path(relative).is_absolute() or not path.is_relative_to(root):
            raise ConfigurationError("PDK 配置必须引用 PDK_ROOT 内的相对路径")
        if not path.is_file():
            raise ToolNotInstalledError("PDK 输入文件缺失", file=relative)
        if not 0 < path.stat().st_size <= 256 * 1024**2:
            raise ConfigurationError("PDK 单文件为空或超过 256 MiB 限额", file=relative)
        paths[target] = path
    if sum(path.stat().st_size for path in paths.values()) > 2 * 1024**3:
        raise ConfigurationError("PDK 暂存集合超过 2 GiB 限额")
    return paths


def render_flow_config(config: PDKConfig, *, top: str, clock: str, period: float,
                       utilization: float, core_space: float) -> str:
    identifier(top)
    identifier(clock)
    if (not all(math.isfinite(value) for value in (period, utilization, core_space))
            or not 0 < period <= 1e6 or not 1 <= utilization <= 70 or not 1 <= core_space <= 1000):
        raise ConfigurationError("后端时钟、利用率或边界参数超出允许范围")
    if any(not re.fullmatch(TOKEN, name) for name in config.clock_buffers):
        raise ConfigurationError("时钟 buffer 标识符非法")
    values = {
        key.upper(): value for key, value in config.model_dump().items()
        if key not in {
            "pdk", "liberty", "tech_lef", "cell_lefs", "gds", "layer_map", "clock_buffers",
        }
    }
    values.update(PDK_ID=config.pdk, TOP=top, CLOCK_PORT=clock, CLOCK_PERIOD=str(period),
                  UTILIZATION=str(utilization), CORE_SPACE=str(core_space),
                  DENSITY=str(min(0.85, utilization / 100 + 0.15)),
                  LEFS=" ".join(
                      ["tech.lef", *[f"cells_{i}.lef" for i in range(len(config.cell_lefs))]]
                  ),
                  CLOCK_BUFFERS=" ".join(config.clock_buffers))
    return "\n".join(f"set {key} {{{value}}}" for key, value in values.items()) + "\n"


def parse_backend_reports(store: ArtifactStore, refs: dict[str, ArtifactRef], *,
                          expected_pdk: str, complete: bool) -> dict:
    evidence: dict[str, ReportLine] = {}
    metrics: dict = {}
    steps: list[str] = []
    for filename in ("report_flow.rpt", "report_gds.rpt"):
        if filename not in refs:
            continue
        lines = store.read_text(refs[filename]).splitlines()
        for index, line in enumerate(lines):
            if line.startswith("PDK "):
                if line != "PDK " + expected_pdk or "pdk" in evidence:
                    raise ConfigurationError("后端 PDK 报告与输入不一致")
                metrics["pdk"] = expected_pdk
                evidence["pdk"] = line_evidence(refs[filename], lines, index)
            if line == "SIGNOFF false":
                evidence["signoff"] = line_evidence(refs[filename], lines, index)
            if line == "TIME_UNIT ns":
                evidence["time_unit"] = line_evidence(refs[filename], lines, index)
            match = re.fullmatch(r"STEP (\w+) COMPLETE", line)
            if match:
                step = match.group(1)
                if len(steps) >= len(STEPS) or step != STEPS[len(steps)]:
                    raise ConfigurationError("后端步骤乱序、重复或未登记", step=step)
                steps.append(step)
                evidence[f"flow_steps.{step}"] = line_evidence(refs[filename], lines, index)
    patterns = {
        "area_um2": ("report_area.rpt", r"Design area\s+([0-9.eE+-]+)\s+(?:u\^2|um\^2|µm²)"),
        # 26Q4 实测：`report_worst_slack -max` 输出 `worst slack max 6.632308`，
        # max/min 限定词在数字前，必须允许，否则整条链路只因为格式合同而失败。
        "wns_ns": ("report_wns.rpt", r"worst slack(?:\s+(?:max|min))?\s+([0-9.eE+-]+)"),
        "drc_violations": (
            "report_router.rpt",
            r"(?:number of violations|total drc violations)\s*[:=]\s*(\d+)",
        ),
    }
    for field, (filename, pattern) in patterns.items():
        if filename not in refs:
            continue
        lines = store.read_text(refs[filename]).splitlines()
        matches = [(i, re.search(pattern, line, re.I)) for i, line in enumerate(lines)]
        matches = [(i, m) for i, m in matches if m]
        if not matches:
            continue
        if field != "drc_violations" and len(matches) != 1:
            raise ConfigurationError("后端指标有歧义", field=field)
        index, match = matches[-1]
        value = int(match.group(1)) if field == "drc_violations" else float(match.group(1))
        if not math.isfinite(value) or (field != "wns_ns" and value < 0):
            raise ConfigurationError("后端指标非法", field=field)
        if field == "wns_ns" and "time_unit" not in evidence:
            raise ConfigurationError("时序报告缺少 ns 单位来源")
        metrics[field] = value
        evidence[field] = line_evidence(refs[filename], lines, index)
    for step in steps:
        outputs = {"floorplan": "floorplan.odb", "place": "place.odb", "cts": "cts.odb",
                   "route": "route.odb", "def": "design.def", "gds": "design.gds"}
        if step in outputs and outputs[step] not in refs:
            raise ConfigurationError("步骤有完成标记但产物缺失", step=step)
    if complete and (tuple(steps) != STEPS or not {"pdk", *patterns}.issubset(metrics)
                     or "signoff" not in evidence or "report_checks.rpt" not in refs):
        raise ConfigurationError("后端报告缺少完成标记、指标或证据；不补零")
    if not complete:
        # 链路没有成功时一律不出数值：失败版本的原始报告仍然归档可查，但面积/时序/DRC
        # 必须留空，否则半程产物会被当成后端结论。
        for field in ("area_um2", "wns_ns", "drc_violations"):
            metrics.pop(field, None)
            evidence.pop(field, None)
    return dict(**metrics, flow_steps=tuple(steps), evidence=evidence)


class OpenROADRunner:
    def __init__(self, executor: ProcessExecutor, store: ArtifactStore) -> None:
        self.executor, self.store = executor, store

    def run(self, *, synthesis: SynthReport, pdk: PDKConfig, clock: str = "clk",
            period_ns: float = 10.0, utilization: float = 30.0, core_space: float = 5.0,
            untrusted: bool = True, pdk_root: Path | None = None) -> BackendReport:
        require_isolation(self.executor, untrusted=untrusted)
        if synthesis.status != "OK" or synthesis.liberty is None:
            raise ConfigurationError("后端需要带真实 Liberty 映射的综合报告")
        config = render_flow_config(pdk, top=synthesis.top, clock=clock, period=period_ns,
                                    utilization=utilization, core_space=core_space)
        workspace = RunWorkspace.create("backend", parent_run_id=synthesis.run_id)
        refs: dict[str, ArtifactRef] = {}
        status: EDAStatus = "ERROR"
        reason = ""
        metrics: dict = {}
        with workspace.active():
            executor = self.executor.for_workspace(workspace.path)
            refs["request"] = self.store.put_json(
                run_id=workspace.run_id, name="backend_request",
                payload={
                    "pdk": pdk.model_dump(mode="json"),
                    "synthesis": synthesis.model_dump(mode="json"),
                    "clock": clock, "period_ns": period_ns, "utilization": utilization,
                    "core_space": core_space, "signoff": False,
                },
            )
            try:
                # 显式传入 PDK 根目录：调用方已解析环境变量，不再二次读取全局状态。
                paths = pdk_inputs(pdk, root=pdk_root)
                total = sum(path.stat().st_size for path in paths.values())
                space = require_space()
                if space["free_bytes"] < space["required_bytes"] + total:
                    raise ConfigurationError("PDK 暂存加运行预算超过磁盘余量")
                for target, source in paths.items():
                    with (workspace.path / target).open("xb") as handle:
                        handle.write(source.read_bytes())
                    refs[target] = artifact_file(
                        self.store, workspace.run_id, workspace.path, target
                    )
                if refs["cells.lib"].checksum != synthesis.liberty.checksum:
                    raise ConfigurationError("后端与综合 Liberty checksum 不一致")
                self.store.verify(synthesis.liberty)
                netlist_ref = synthesis.artifacts["netlist.v"]
                with (workspace.path / "netlist.v").open("xb") as handle:
                    handle.write(self.store.read_bytes(netlist_ref))
                refs["netlist.v"] = netlist_ref
                exclusive_text(workspace.path / "config.tcl", config)
                flow = (repository_root() / "examples/fifo/backend/flow.tcl").read_text("utf-8")
                exclusive_text(workspace.path / "flow.tcl", flow)
                streamout = (Path(__file__).with_name("streamout.py")).read_text("utf-8")
                exclusive_text(workspace.path / "streamout.py", streamout)
                exclusive_text(workspace.path / "streamout.json", json.dumps({"top": synthesis.top,
                    "lefs": [name for name in paths if name.endswith(".lef")],
                    "gds": [name for name in paths if name.endswith(".gds")]}))
                for name in ("config.tcl", "flow.tcl", "streamout.py", "streamout.json"):
                    refs[name] = artifact_file(self.store, workspace.run_id, workspace.path, name)
                probes = {name: probe_tool(executor, name) for name in ("openroad", "klayout")}
                refs["environment"] = self.store.put_json(
                    run_id=workspace.run_id, name="environment",
                    payload={name: item.model_dump(mode="json") for name, item in probes.items()},
                    kind=ArtifactKind.ENVIRONMENT,
                )
                failed = next((item for item in probes.values() if item.status != "OK"), None)
                if failed:
                    status, reason = failed.status, failed.reason
                else:
                    result = executor.run("openroad.flow", positionals=("flow.tcl",))
                    refs["openroad_execution"] = execution_artifact(
                        self.store, workspace.run_id, result, name="openroad_execution"
                    )
                    if result.timed_out:
                        status, reason = "TIMEOUT", "OpenROAD 超时，部分产物保留"
                    elif command_missing(result):
                        status, reason = "NOT_INSTALLED", "执行环境缺少 OpenROAD"
                    elif result.exit_code:
                        status = "UNSUPPORTED"
                        reason = "OpenROAD/PDK/输入组合被工具拒绝；原始报错已归档，未修改 LEF/LIB"
                    else:
                        stream = executor.run("klayout.streamout", positionals=("streamout.py",))
                        refs["gds_execution"] = execution_artifact(
                            self.store, workspace.run_id, stream, name="gds_execution"
                        )
                        if stream.timed_out:
                            status = "TIMEOUT"
                        elif command_missing(stream):
                            status = "NOT_INSTALLED"
                        elif stream.exit_code:
                            status = "UNSUPPORTED"
                        else:
                            status = "OK"
                        reason = "" if status == "OK" else "KLayout 导出未完成；原始报错已归档"
            except ToolNotInstalledError as exc:
                status, reason = "NOT_INSTALLED", exc.message
            except (ConfigurationError, KeyError) as exc:
                status, reason = "UNSUPPORTED", str(exc)
            finally:
                for path in sorted(workspace.path.iterdir()):
                    keep = path.suffix in {".rpt", ".odb", ".def", ".gds", ".guide"}
                    if path.is_file() and keep and path.stat().st_size:
                        refs[path.name] = artifact_file(
                            self.store, workspace.run_id, workspace.path, path.name
                        )
            try:
                metrics = parse_backend_reports(
                    self.store, refs, expected_pdk=pdk.pdk, complete=status == "OK"
                )
                if status == "OK" and metrics.get("drc_violations") != 0:
                    status, reason = "ERROR", "详细布线器报告存在违规；不是签核 DRC"
            except ConfigurationError as exc:
                status, reason, metrics = "ERROR", exc.message, {}
        report = BackendReport(
            status=status, run_id=workspace.run_id,
            isolation="docker" if self.executor.sandboxed else "none", reason=reason,
            artifacts=refs, **metrics,
        )
        self.store.put_json(
            run_id=workspace.run_id, name="backend_report", payload=report.model_dump(mode="json")
        )
        return report
