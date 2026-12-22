"""OpenROAD-flow-scripts（ORFS）报告解析与运行。

与 :mod:`app.tools.eda.openroad` 的边界：
- ``openroad.py`` 是自研 Tcl 流程（自渲染 config.tcl + 自定义报告格式），
  依赖调用方预先暂存 PDK 文件，产物报告形如 ``STEP xxx COMPLETE``；
- 本模块驱动 ORFS 的 ``make`` 固定阶段，PDK 由平台目录提供，指标全部来自
  ``logs/<platform>/<design>/base/6_report.json``。

两者并列存在，互不替换。

红线：
- ``signoff`` 恒为 ``False``、``simulation_pass`` 恒为 ``False``；
- 指标只从 ORFS 自己的报告文件读取，缺失一律 ``None``，**不补零、不估算**；
- ``complete=True`` 时必需指标缺失即抛错，不允许用部分数据冒充完成。
- 产物只落 :class:`~app.runtime.workspace.RunWorkspace`，不写 ``examples/``。
"""
from __future__ import annotations

import json
import math
import os
import re
from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from app.errors import CommandNotAllowedError, ConfigurationError, ToolNotInstalledError
from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind
from app.tools.eda.placement import Constraint
from app.runtime.process import ProcessExecutor
from app.runtime.resource_guardian import ResourceGuardian, capacity_block
from app.runtime.workspace import RunWorkspace
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.evidence import (
    EDAStatus,
    ReportLine,
    artifact_file,
    exclusive_text,
    execution_artifact,
    require_isolation,
)

#: ORFS 安装根目录默认值；可用 ``ORFS_ROOT`` 覆盖。
DEFAULT_ORFS_ROOT = "/OpenROAD-flow-scripts"

#: 驱动顺序；任一阶段失败即停止，不继续后续阶段。
ORFS_TARGETS: tuple[str, ...] = ("synth", "floorplan", "place", "cts", "route", "finish")

#: 顶层模块名与平台名只接受简单标识符，杜绝把任意内容写进 config.mk。
_TOKEN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_PLATFORM = re.compile(r"^[a-z0-9][a-z0-9_]*$")


def _token(value: str, kind: str) -> str:
    if not _TOKEN.match(value):
        raise ConfigurationError(f"{kind} 只接受简单 HDL 标识符", value=value)
    return value


def _platform(value: str) -> str:
    if not _PLATFORM.match(value):
        raise ConfigurationError("平台名只接受小写字母数字与下划线", value=value)
    return value


# ---------------------------------------------------------------------------
# PPA 指标
# ---------------------------------------------------------------------------


class OrfsPPA(BaseModel):
    """ORFS ``6_report.json`` 中的 PPA 指标。

    所有字段可空：ORFS 未产出该键时保持 ``None``，绝不填 0。
    """

    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)

    # 面积（um^2）。instance_area 不含 filler，core/die 是物理边界。
    instance_area_um2: float | None = Field(default=None, ge=0)
    core_area_um2: float | None = Field(default=None, ge=0)
    die_area_um2: float | None = Field(default=None, ge=0)
    utilization: float | None = Field(default=None, ge=0, le=1)

    # 单元计数。instance_count 含 filler/tap，stdcell_count 不含。
    instance_count: int | None = Field(default=None, ge=0)
    stdcell_count: int | None = Field(default=None, ge=0)
    sequential_count: int | None = Field(default=None, ge=0)

    # 时序（ns / Hz）。ws 为正表示满足约束。
    setup_ws_ns: float | None = None
    setup_tns_ns: float | None = None
    hold_ws_ns: float | None = None
    hold_tns_ns: float | None = None
    fmax_hz: float | None = Field(default=None, ge=0)

    # 功耗（W）
    power_total_w: float | None = Field(default=None, ge=0)
    power_internal_w: float | None = Field(default=None, ge=0)
    power_switching_w: float | None = Field(default=None, ge=0)
    power_leakage_w: float | None = Field(default=None, ge=0)

    # DRV / 流程
    setup_violation_count: int | None = Field(default=None, ge=0)
    hold_violation_count: int | None = Field(default=None, ge=0)
    flow_error_count: int | None = Field(default=None, ge=0)
    flow_warning_count: int | None = Field(default=None, ge=0)


class OrfsReport(BaseModel):
    """ORFS 后端执行报告。``signoff`` 恒为 False。"""

    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)

    signoff: Literal[False] = False
    simulation_pass: Literal[False] = False
    status: EDAStatus
    run_id: str
    platform: str
    design: str
    isolation: str
    reason: str = ""
    ppa: OrfsPPA | None = None
    artifacts: dict[str, ArtifactRef] = Field(default_factory=dict)
    evidence: dict[str, ReportLine] = Field(default_factory=dict)
    #: 详细布线器 DRC 违规数。报告文件为空表示 0 条（OpenROAD 约定），此时该字段为 0。
    route_drc_violations: int | None = Field(default=None, ge=0)
    #: 本报告的时序口径：单 corner、非签核。
    timing_scope: str = "single_corner_orfs_finish"
    #: 本报告的 DRC 口径：仅详细布线器，非签核 DRC。
    drc_scope: str = "detailed_router_only"


# ---------------------------------------------------------------------------
# 解析
# ---------------------------------------------------------------------------

#: ORFS 6_report.json 键 → OrfsPPA 字段。
_METRIC_KEYS: dict[str, str] = {
    "finish__design__instance__area": "instance_area_um2",
    "finish__design__core__area": "core_area_um2",
    "finish__design__die__area": "die_area_um2",
    "finish__design__instance__utilization": "utilization",
    "finish__design__instance__count": "instance_count",
    "finish__design__instance__count__stdcell": "stdcell_count",
    "finish__design__instance__count__class:sequential_cell": "sequential_count",
    "finish__timing__setup__ws": "setup_ws_ns",
    "finish__timing__setup__tns": "setup_tns_ns",
    "finish__timing__hold__ws": "hold_ws_ns",
    "finish__timing__hold__tns": "hold_tns_ns",
    "finish__timing__fmax": "fmax_hz",
    "finish__power__total": "power_total_w",
    "finish__power__internal__total": "power_internal_w",
    "finish__power__switching__total": "power_switching_w",
    "finish__power__leakage__total": "power_leakage_w",
    "finish__timing__drv__setup_violation_count": "setup_violation_count",
    "finish__timing__drv__hold_violation_count": "hold_violation_count",
    "finish__flow__errors__count": "flow_error_count",
    "finish__flow__warnings__count": "flow_warning_count",
}

#: ``complete=True`` 时必须存在的字段；缺任何一项都拒绝声称完成。
_REQUIRED_FOR_COMPLETE: frozenset[str] = frozenset({
    "instance_area_um2",
    "stdcell_count",
    "setup_ws_ns",
    "setup_tns_ns",
    "hold_ws_ns",
    "fmax_hz",
    "power_total_w",
    "setup_violation_count",
    "hold_violation_count",
    "flow_error_count",
})


def parse_orfs_report_json(payload: bytes | str) -> OrfsPPA:
    """解析 ORFS ``6_report.json`` 正文为 :class:`OrfsPPA`。

    键不存在时对应字段保持 ``None``；值类型非法或越界时抛
    :class:`ConfigurationError`，不做猜测性转换。
    """
    try:
        data = json.loads(payload)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ConfigurationError(f"ORFS 报告不是合法 JSON: {type(exc).__name__}") from exc
    if not isinstance(data, dict):
        raise ConfigurationError("ORFS 报告顶层必须是对象")

    values: dict[str, float | int] = {}
    for key, field in _METRIC_KEYS.items():
        if key not in data:
            continue
        raw = data[key]
        # 布尔在 JSON 里是 int 子类，必须显式拒绝，避免 True 变成 1。
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            raise ConfigurationError("ORFS 指标类型非法", field=field, key=key)
        if not math.isfinite(float(raw)):
            raise ConfigurationError("ORFS 指标非有限值", field=field, key=key)
        if field.endswith("_count"):
            if int(raw) != float(raw):
                raise ConfigurationError("ORFS 计数不是整数", field=field, key=key)
            values[field] = int(raw)
        else:
            values[field] = float(raw)

    try:
        return OrfsPPA(**values)
    except Exception as exc:  # pydantic 校验失败：值越界或类型不符
        raise ConfigurationError(f"ORFS 指标校验失败: {exc}") from exc


def require_complete(ppa: OrfsPPA) -> None:
    """``complete`` 语义：必需指标缺失即拒绝，不补零、不用部分数据冒充完成。"""
    missing = sorted(
        field for field in _REQUIRED_FOR_COMPLETE
        if getattr(ppa, field) is None
    )
    if missing:
        raise ConfigurationError("ORFS 报告缺少完成必需指标；不补零", missing=missing)


def parse_route_drc_report(text: str) -> int:
    """解析 ``5_route_drc.rpt`` 的违规数。

    OpenROAD 详细布线器约定：DRC 违规逐条写入该文件，**空文件表示 0 条**。
    非空时按行计数（每条违规以 ``violation type:`` 开头），不做正则猜测。
    """
    if not text.strip():
        return 0
    return sum(1 for line in text.splitlines() if line.strip().lower().startswith("violation type:"))


# ---------------------------------------------------------------------------
# 产物收集
# ---------------------------------------------------------------------------

#: ORFS 终态产物（相对 ``results/<platform>/<design>/base/``）。
FINAL_ARTIFACTS: tuple[str, ...] = (
    "6_final.gds",
    "6_final.def",
    "6_final.spef",
    "6_final.v",
    "6_final.odb",
    "6_final.sdc",
)


def orfs_result_root(work_home: Path, *, platform: str, design: str) -> Path:
    """返回 ORFS 结果根目录。"""
    return work_home / "results" / platform / design / "base"


def orfs_log_root(work_home: Path, *, platform: str, design: str) -> Path:
    """返回 ORFS 日志根目录（``6_report.json`` 在此）。"""
    return work_home / "logs" / platform / design / "base"


def orfs_report_root(work_home: Path, *, platform: str, design: str) -> Path:
    """返回 ORFS 文本报告根目录。"""
    return work_home / "reports" / platform / design / "base"


# ---------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------


def resolve_orfs_root(explicit: Path | None = None) -> Path:
    """解析 ORFS 安装根目录。显式入参优先于环境变量。"""
    value = os.environ.get("ORFS_ROOT", "").strip() or DEFAULT_ORFS_ROOT
    root = (explicit if explicit is not None else Path(value)).expanduser()
    # Windows 宿主不能给容器的绝对路径加上当前盘符。
    if os.name == "nt" and root.root and not root.drive:
        return root
    return root.resolve()


def orfs_tool_paths(root: Path) -> dict[str, Path]:
    """ORFS 安装布局下工具的绝对路径。

    这些可执行文件**不在 PATH 上**，因此不能用 ``probe_tool`` 探测（会得到假
    ``NOT_INSTALLED``），必须按安装布局核对；核对位置见 :func:`_probe_execution_site`。
    """
    return {
        "openroad": root / "tools" / "install" / "OpenROAD" / "bin" / "openroad",
        "yosys": root / "tools" / "install" / "yosys" / "bin" / "yosys",
    }


def _probe_execution_site(
    executor: ProcessExecutor, *, tools: dict[str, Path], flow_dir: Path
) -> tuple[list[str], bool]:
    """在**执行位置**核对 ORFS 组件，返回 ``(缺失工具名, flow 目录是否缺失)``。

    核对必须发生在工具真正运行的地方：宿主模式看本地文件系统；沙箱模式下 ORFS
    只存在于镜像里，宿主侧 ``is_file()`` 必然为假（会得到假 ``NOT_INSTALLED``），
    必须进容器用白名单命令 ``orfs.tool_probe``（``test -f`` / ``test -d``）判定。
    """
    if not executor.sandboxed:
        missing = sorted(name for name, path in tools.items() if not path.is_file())
        return missing, not flow_dir.is_dir()

    missing: list[str] = []
    flow_missing = False
    checks: tuple[tuple[str, str, Path], ...] = (
        *((name, "-f", path) for name, path in tools.items()),
        ("flow", "-d", flow_dir),
    )
    for name, flag, path in checks:
        result = executor.run(
            "orfs.tool_probe", flags=(flag,), positionals=(path.as_posix(),), timeout_s=60.0
        )
        if result.timed_out or result.exit_code != 0:
            if name == "flow":
                flow_missing = True
            else:
                missing.append(name)
    return sorted(missing), flow_missing


def render_config_mk(*, top: str, platform: str, design_dir: Path,
                     core_utilization: int) -> str:
    """生成 ORFS ``config.mk``。只写固定配方变量，不接受任意 Make 变量。"""
    if not 1 <= core_utilization <= 95:
        raise ConfigurationError("core 利用率超出允许范围 1..95", value=core_utilization)
    return (
        f"export DESIGN_NAME = {top}\n"
        f"export PLATFORM = {platform}\n"
        "\n"
        f"export VERILOG_FILES = {design_dir.as_posix()}/src/{top}.sv\n"
        f"export SDC_FILE = {design_dir.as_posix()}/constraint.sdc\n"
        "\n"
        f"export CORE_UTILIZATION = {core_utilization}\n"
        "export CORE_ASPECT_RATIO = 1\n"
        "export CORE_MARGIN = 2\n"
        "export PLACE_DENSITY = 0.60\n"
        "export TNS_END_PERCENT = 100\n"
    )


def macro_libraries(platform: str, rtl_source: bytes) -> str:
    """仅识别镜像内已核验的 Sky130HD 硬宏；路径不接受用户插值。"""
    if platform != 'sky130hd':
        return ''
    source = re.sub(rb'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"', b' ', rtl_source, flags=re.S)
    if not re.search(rb'\bmultiply_add_64x64\s+[a-zA-Z_][\w$]*\s*\(', source):
        return ''
    root = '$(DESIGN_HOME)/sky130hd/microwatt'
    return (
        f'export ADDITIONAL_LEFS = {root}/lef/multiply_add_64x64.lef\n'
        f'export ADDITIONAL_LIBS = {root}/lib/multiply_add_64x64.lib\n'
        f'export ADDITIONAL_GDS = {root}/gds/multiply_add_64x64.gds.gz\n'
    )


def render_constraint_sdc(*, clock_port: str, clock_period_ns: float) -> str:
    """生成最小 SDC：单时钟 + 输入输出延迟。"""
    if not 0 < clock_period_ns <= 1e6 or not math.isfinite(clock_period_ns):
        raise ConfigurationError("时钟周期超出允许范围", value=clock_period_ns)
    return (
        f"set clk_name {clock_port}\n"
        f"set clk_port_name {clock_port}\n"
        f"set clk_period {clock_period_ns}\n"
        "\n"
        "set clk_port [get_ports $clk_port_name]\n"
        "create_clock -name $clk_name -period $clk_period $clk_port\n"
        "\n"
        "set non_clock_inputs [all_inputs -no_clocks]\n"
        "set_input_delay 2.0 -clock $clk_name $non_clock_inputs\n"
        "set_output_delay 2.0 -clock $clk_name [all_outputs]\n"
    )


class OrfsRunner:
    """驱动 ORFS ``make`` 固定阶段并归档真实产物。

    与 :class:`~app.tools.eda.openroad.OpenROADRunner` 并列：后者走自研 Tcl，
    本类走 ORFS 平台。产物全部落 ``RunWorkspace``。
    """

    def __init__(self, executor: ProcessExecutor, store: ArtifactStore) -> None:
        self.executor = executor
        self.store = store
        self.resource_sink: Callable[[dict[str, object]], None] | None = None

    def run(
        self,
        *,
        rtl_source: bytes,
        top: str,
        platform: str = "sky130hd",
        clock_port: str = "clk",
        clock_period_ns: float = 10.0,
        core_utilization: int = 40,
        constraint: Constraint | None = None,
        untrusted: bool = True,
        orfs_root: Path | None = None,
        timeout_s: float = 3600.0,
    ) -> OrfsReport:
        require_isolation(self.executor, untrusted=untrusted)
        top = _token(top, "顶层模块名")
        platform = _platform(platform)
        clock_port = _token(clock_port, "时钟端口名")
        if not rtl_source:
            raise ConfigurationError("RTL 源文件为空")

        root = resolve_orfs_root(orfs_root)
        tools = orfs_tool_paths(root)
        flow_dir = root / "flow"

        workspace = RunWorkspace.create("orfs")
        refs: dict[str, ArtifactRef] = {}
        status: EDAStatus = "ERROR"
        reason = ""
        ppa: OrfsPPA | None = None
        drc: int | None = None

        with workspace.active():
            executor = self.executor.for_workspace(workspace.path)
            refs["request"] = self.store.put_json(
                run_id=workspace.run_id, name="orfs_request",
                payload={
                    "top": top, "platform": platform, "clock_port": clock_port,
                    "clock_period_ns": clock_period_ns,
                    "core_utilization": core_utilization,
                    "constraint": constraint.model_dump() if constraint else None,
                    "sandbox_image": executor.sandbox_image if executor.sandboxed else None,
                    "sandbox_resources": getattr(executor, "sandbox_resources", None),
                    "orfs_root": str(root), "signoff": False,
                },
            )

            # 工具核对：必须发生在执行位置（沙箱下是容器内），不能用 PATH 探测
            # （ORFS 镜像里 yosys/openroad 不在 PATH）。
            try:
                missing, flow_missing = _probe_execution_site(
                    executor, tools=tools, flow_dir=flow_dir
                )
            except ToolNotInstalledError as exc:
                status, reason = "NOT_INSTALLED", exc.message
            except CommandNotAllowedError as exc:
                # 沙箱模式下 root 必须是容器内 POSIX 路径；路径形态不符是环境不匹配，
                # 不是“工具不存在”，如实报 UNSUPPORTED。
                status, reason = "UNSUPPORTED", f"ORFS 路径未通过白名单校验: {exc.message}"
            except ConfigurationError as exc:
                # 探测阶段的包装/工作目录错误：与 _drive 的处理保持一致。
                status, reason = "UNSUPPORTED", str(exc)
            else:
                if missing:
                    status = "NOT_INSTALLED"
                    reason = f"ORFS 工具缺失: {', '.join(missing)}（root={root}）"
                elif flow_missing:
                    status = "NOT_INSTALLED"
                    reason = f"ORFS flow 目录不存在: {flow_dir}"
                else:
                    try:
                        status, reason, ppa, drc = self._drive(
                            executor=executor,
                            workspace=workspace,
                            refs=refs,
                            rtl_source=rtl_source, constraint=constraint,
                            top=top, platform=platform,
                            clock_port=clock_port,
                            clock_period_ns=clock_period_ns,
                            core_utilization=core_utilization,
                            flow_dir=flow_dir,
                            tools=tools,
                            timeout_s=timeout_s,
                        )
                    except ToolNotInstalledError as exc:
                        status, reason = "NOT_INSTALLED", exc.message
                    except (ConfigurationError, KeyError) as exc:
                        status, reason = "UNSUPPORTED", str(exc)

        report = OrfsReport(
            status=status, run_id=workspace.run_id, platform=platform,
            design=top, isolation="docker" if self.executor.sandboxed else "none",
            reason=reason, ppa=ppa, artifacts=refs,
            route_drc_violations=drc,
        )
        self.store.put_json(
            run_id=workspace.run_id, name="orfs_report",
            payload=report.model_dump(mode="json"),
        )
        return report

    # ------------------------------------------------------------------

    def _drive(self, *, executor: ProcessExecutor, workspace: RunWorkspace,
               refs: dict[str, ArtifactRef], rtl_source: bytes, top: str,
               platform: str, clock_port: str, clock_period_ns: float,
               core_utilization: int, flow_dir: Path, tools: dict[str, Path],
               timeout_s: float, constraint: Constraint | None = None) -> tuple[EDAStatus, str, OrfsPPA | None, int | None]:
        design_dir = workspace.path / "design"
        (design_dir / "src").mkdir(parents=True, exist_ok=True)

        # RTL 与约束：exclusive_text/独占写，不覆盖既有文件。
        rtl_path = design_dir / "src" / f"{top}.sv"
        with rtl_path.open("xb") as handle:
            handle.write(rtl_source)
        refs[f"{top}.sv"] = artifact_file(
            self.store, workspace.run_id, workspace.path, f"design/src/{top}.sv",
            kind=ArtifactKind.RTL,
        )

        config_path = design_dir / "config.mk"
        config = render_config_mk(top=top, platform=platform, design_dir=design_dir,
                                  core_utilization=core_utilization)
        config += macro_libraries(platform, rtl_source)
        if constraint:
            stage, script = constraint.hook()
            exclusive_text(design_dir / 'placement.tcl', script)
            config += f'export {stage} = {design_dir.as_posix()}/placement.tcl\n'
            refs['placement.tcl'] = artifact_file(self.store, workspace.run_id, workspace.path,
                                                  'design/placement.tcl')
        exclusive_text(config_path, config)
        sdc_path = design_dir / "constraint.sdc"
        exclusive_text(sdc_path, render_constraint_sdc(
            clock_port=clock_port, clock_period_ns=clock_period_ns,
        ))
        for name in ("config.mk", "constraint.sdc"):
            refs[name] = artifact_file(
                self.store, workspace.run_id, workspace.path, f"design/{name}",
            )

        # 逐阶段驱动；任一阶段失败即停止，不继续后续阶段。
        for target in ORFS_TARGETS:
            summary: dict[str, object] = {"stage": target, "execution_id": uuid4().hex}

            def publish(data: dict[str, object], identity: dict[str, object] = summary) -> None:
                if data.get("finished"):
                    identity.update(data)
                if self.resource_sink:
                    self.resource_sink({**identity, **data})

            guardian = None
            stage_executor = executor
            with TemporaryDirectory(prefix="cda-orfs-") as directory:
                if isinstance(executor, ProcessExecutor) and executor.sandbox_resources:
                    if reason := capacity_block(executor.sandbox_memory_mib):
                        publish(reason.event())
                        refs[f"orfs_{target}_resources"] = self.store.put_json(
                            run_id=workspace.run_id, name=f"orfs_{target}_resources", payload=summary)
                        return "ERROR", f"ORFS {target} · {reason}", None, None
                    receipt = Path(directory) / "cid"
                    stage_executor = executor.with_container_receipt(receipt)
                    guardian = ResourceGuardian(executor.with_argv_wrapper(None), receipt, publish, timeout_s)
                    guardian.start()
                try:
                    result = stage_executor.run(
                        "orfs.flow",
                        flags=("-C",),
                        positionals=(
                            flow_dir.as_posix(),
                            f"DESIGN_CONFIG={config_path}",
                            f"WORK_HOME={workspace.path}",
                            target,
                        ),
                        env={
                            # 宿主模式下生效；沙箱 wrapper 不透传 -e，容器内靠 ORFS
                            # variables.mk 的 ?= 默认值（与 tools 同一安装布局）。
                            "OPENROAD_EXE": str(tools["openroad"]),
                            "YOSYS_EXE": str(tools["yosys"]),
                        },
                        timeout_s=timeout_s,
                    )
                finally:
                    if guardian:
                        guardian.close()
                if guardian:
                    guardian.finish(failed=result.exit_code != 0, timed_out=result.timed_out)
                    refs[f"orfs_{target}_resources"] = self.store.put_json(
                        run_id=workspace.run_id, name=f"orfs_{target}_resources", payload=summary)
            refs[f"orfs_{target}_execution"] = execution_artifact(
                self.store, workspace.run_id, result, name=f"orfs_{target}_execution",
            )
            if result.timed_out:
                return "TIMEOUT", f"ORFS {target} 阶段超时", None, None
            if summary.get("cause") == "oom":
                return "ERROR", f"ORFS {target} · OOM，内存不足，执行进程被终止", None, None
            if summary.get("cause") == "interrupted":
                return "ERROR", f"ORFS {target} · 容器收到外部终止信号", None, None
            if result.exit_code != 0:
                # 原始报错已归档，不改 LEF/LIB、不放宽参数。
                return (
                    "UNSUPPORTED",
                    f"ORFS {target} 阶段失败（exit={result.exit_code}）；原始日志已归档",
                    None,
                    None,
                )

            if constraint and target == 'place':
                receipt = workspace.path / 'placement.count'
                if (receipt.is_symlink() or not receipt.is_file() or receipt.stat().st_size > 16
                        or not re.fullmatch(rb'[1-9][0-9]*\s*', receipt.read_bytes())):
                    return 'UNSUPPORTED', 'ORFS placement hook not applied', None, None
                refs['placement.count'] = artifact_file(self.store, workspace.run_id, workspace.path,
                                                        'placement.count')

        result_data = self._collect(workspace, refs, platform=platform, top=top)
        if constraint and result_data[0] == 'OK':
            from app.errors import ConflictError
            try:
                constraint.check_def(self.store.read_bytes(refs['6_final.def']), final=True)
            except ConflictError as exc:
                return 'ERROR', exc.message, None, None
        return result_data

    def _collect(self, workspace: RunWorkspace, refs: dict[str, ArtifactRef], *,
                 platform: str, top: str) -> tuple[EDAStatus, str, OrfsPPA | None, int | None]:
        result_root = orfs_result_root(workspace.path, platform=platform, design=top)
        log_root = orfs_log_root(workspace.path, platform=platform, design=top)
        report_root = orfs_report_root(workspace.path, platform=platform, design=top)

        # 终态产物：缺失即不归档，绝不伪造。
        for name in FINAL_ARTIFACTS:
            candidate = result_root / name
            if candidate.is_file() and candidate.stat().st_size:
                refs[name] = artifact_file(
                    self.store, workspace.run_id, workspace.path,
                    str(candidate.relative_to(workspace.path)),
                    kind=ArtifactKind.BACKEND,
                )

        # Keep each routing checkpoint distinct. Empty reports carry no coordinates.
        for name in (
            "6_finish.rpt", "congestion.rpt", "congestion_post_repair_design.rpt",
            "congestion_post_repair_timing.rpt",
        ):
            diagnostic = report_root / name
            if diagnostic.is_file() and not diagnostic.is_symlink() and diagnostic.stat().st_size:
                refs[name] = artifact_file(
                    self.store, workspace.run_id, workspace.path,
                    str(diagnostic.relative_to(workspace.path)), kind=ArtifactKind.REPORT,
                )

        metrics_file = log_root / "6_report.json"
        if not metrics_file.is_file():
            return "ERROR", "ORFS 未产出 6_report.json；不补零、不估算", None, None
        refs["6_report.json"] = artifact_file(
            self.store, workspace.run_id, workspace.path,
            str(metrics_file.relative_to(workspace.path)),
            kind=ArtifactKind.REPORT,
        )
        ppa = parse_orfs_report_json(self.store.read_bytes(refs["6_report.json"]))

        drc_file = report_root / "5_route_drc.rpt"
        drc_violations: int | None = None
        if drc_file.is_file():
            # 空文件 = 0 违规，是 OpenROAD 的合法约定而非产物缺失；
            # artifact_file 拒绝空文件，因此只在非空时归档，违规数另行解析入报告。
            drc_text = drc_file.read_text(encoding="utf-8", errors="replace")
            drc_violations = parse_route_drc_report(drc_text)
            if drc_file.stat().st_size:
                refs["5_route_drc.rpt"] = artifact_file(
                    self.store, workspace.run_id, workspace.path,
                    str(drc_file.relative_to(workspace.path)),
                    kind=ArtifactKind.REPORT,
                )

        # 完成门槛：必需指标缺失即拒绝，不用部分数据冒充完成。
        require_complete(ppa)
        if "6_final.gds" not in refs:
            return "ERROR", "ORFS 未产出 6_final.gds；链路未走到 GDS", None, drc_violations
        return "OK", "", ppa, drc_violations
