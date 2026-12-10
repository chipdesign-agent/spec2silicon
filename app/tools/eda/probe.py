"""显式环境探测及 COMPAT 小节渲染；导入和渲染均不执行工具、不修改文件。"""
from __future__ import annotations

import json
import os
import re
import shutil
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.errors import ConfigurationError, ToolNotInstalledError
from app.models.execution import ExecutionResult
from app.runtime.process import ProcessExecutor
from app.runtime.workspace import scratch_root

ProbeStatus = Literal["OK", "NOT_INSTALLED", "UNSUPPORTED"]
PROBES = {
    "yosys": "yosys.version", "sby": "sby.version", "slang": "yosys.slang",
    "yices": "yices.version", "z3": "z3.version", "boomer": "boomer.version",
    "boolector": "boolector.version", "bitwuzla": "bitwuzla.version",
    "yowasp": "yowasp.version", "yowasp_smtbmc": "yowasp.smtbmc",
    "openroad": "openroad.version", "klayout": "klayout.version",
    "netlistsvg": "netlistsvg.version",
    # 商业综合器（探测命令需白名单登记后才可执行）
    "dc": "dc.version", "genus": "genus.version", "vivado": "vivado.version",
}
# boomer 按用户给定名称独立探测；不擅自当成 boolector 或 SBY 求解器。
SBY_SOLVERS = ("z3", "yices", "boolector", "bitwuzla")


class ProbeItem(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    status: ProbeStatus
    raw_output: str = ""
    reason: str = ""
    execution: ExecutionResult | None = None
    details: dict[str, object] = Field(default_factory=dict)


class EDAEnvironment(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    schema_version: Literal[1] = 1
    captured_at: datetime
    isolation: Literal["none", "docker"]
    image: str = ""
    items: dict[str, ProbeItem]
    formal_status: ProbeStatus
    backend_status: ProbeStatus
    solver: str | None = None
    combination_verified: Literal[False] = False


def command_missing(result: ExecutionResult) -> bool:
    """容器内缺工具不等同宿主缺 docker；仅识别明确的命令缺失诊断。"""
    text = result.combined_output.lower()
    return result.exit_code == 127 and any(token in text for token in
        ("no such file or directory", "executable file not found", "command not found"))


def probe_tool(executor: ProcessExecutor, name: str) -> ProbeItem:
    key = PROBES[name]
    try:
        result = executor.run(key)
    except ToolNotInstalledError as exc:
        return ProbeItem(status="NOT_INSTALLED", reason=exc.message)
    raw = result.combined_output
    status: ProbeStatus = "OK"
    reason = ""
    if command_missing(result) or (name == "netlistsvg" and "MODULE_NOT_FOUND" in raw):
        status, reason = "NOT_INSTALLED", "执行环境中缺少命令或 netlistsvg 软件包"
    elif (result.exit_code != 0 or result.timed_out or result.stdout_truncated
          or result.stderr_truncated or not raw.strip()):
        status, reason = "UNSUPPORTED", "探测失败、超时、输出截断或输出为空"
    elif name == "slang" and ("read_slang" not in raw or "No such command" in raw):
        status, reason = "UNSUPPORTED", "缺少 bind 所需的 read_slang 前端"
    elif name not in {"slang", "yowasp_smtbmc"} and not re.search(r"\d+\.\d+|[0-9a-f]{7,40}", raw):
        status, reason = "UNSUPPORTED", "输出中没有可识别版本；保留原文，不猜测版本"
    elif name == "boomer":
        status, reason = "UNSUPPORTED", "已探测该命令，但未登记 boomer 的 SBY 引擎映射"
    return ProbeItem(status=status, raw_output=raw, reason=reason, execution=result)


def probe_pdk(env: Mapping[str, str]) -> ProbeItem:
    configured = env.get("PDK_ROOT", "")
    if not configured:
        return ProbeItem(status="NOT_INSTALLED", reason="PDK_ROOT 未配置")
    root = Path(configured).expanduser().resolve()
    if not root.is_dir():
        return ProbeItem(
            status="NOT_INSTALLED", reason="PDK_ROOT 目录不存在", details={"root": str(root)}
        )
    try:
        candidates = [root] if (root / "libs.ref").is_dir() else sorted(root.iterdir())
        found = [
            path.name for path in candidates
            if path.is_dir() and (path / "libs.ref").is_dir()
        ]
    except OSError as exc:
        return ProbeItem(status="UNSUPPORTED", reason=str(exc), details={"root": str(root)})
    return ProbeItem(status="OK" if found else "UNSUPPORTED",
        reason="仅宿主文件布局检查；LEF/LIB/GDS 与工具兼容性需实际载入确认",
        details={"root": str(root), "pdks": found, "scope": "host_filesystem", "compatible": None})


def probe_disk(path: Path, *, required_bytes: int) -> ProbeItem:
    if required_bytes < 0:
        raise ConfigurationError("磁盘最低余量不得为负")
    target = path.resolve()
    while not target.exists():
        target = target.parent
    try:
        usage = shutil.disk_usage(target)
    except OSError as exc:
        return ProbeItem(status="UNSUPPORTED", reason=str(exc))
    return ProbeItem(status="OK" if usage.free >= required_bytes else "UNSUPPORTED",
        reason="宿主 scratch 所在文件系统；不是空间预留",
        details={"path": str(target), "free_bytes": usage.free, "total_bytes": usage.total,
                 "required_bytes": required_bytes})


def group_status(items: list[ProbeItem]) -> ProbeStatus:
    if any(item.status == "NOT_INSTALLED" for item in items):
        return "NOT_INSTALLED"
    return "OK" if all(item.status == "OK" for item in items) else "UNSUPPORTED"


def probe_environment(
    executor: ProcessExecutor, *, env: Mapping[str, str] | None = None
) -> EDAEnvironment:
    source = os.environ if env is None else env
    items = {name: probe_tool(executor, name) for name in PROBES}
    items["pdk"] = probe_pdk(source)
    try:
        required = int(source.get("CDA_MIN_FREE_BYTES", str(5 * 1024**3)))
    except ValueError as exc:
        raise ConfigurationError("CDA_MIN_FREE_BYTES 必须是整数 byte") from exc
    items["disk"] = probe_disk(scratch_root(), required_bytes=required)
    solver = next((name for name in SBY_SOLVERS if items[name].status == "OK"), None)
    solver_status: ProbeStatus = "OK" if solver else (
        "UNSUPPORTED" if any(items[name].status == "UNSUPPORTED" for name in SBY_SOLVERS)
        else "NOT_INSTALLED")
    solver_item = ProbeItem(status=solver_status, reason="至少一个登记求解器")
    return EDAEnvironment(captured_at=datetime.now(UTC),
        isolation="docker" if executor.sandboxed else "none", image=executor.sandbox_image,
        items=items, solver=solver,
        formal_status=group_status(
            [items[name] for name in ("yosys", "sby", "slang", "disk")] + [solver_item]
        ),
        backend_status=group_status(
            [items[name] for name in ("yosys", "openroad", "klayout", "pdk", "disk")]
        ))


def render_compat_sections(report: EDAEnvironment | None = None) -> str:
    """返回可人工追加的 §9/§12 文本；None 生成未探测模板。"""
    sections = []
    for number, title, names in (
        (
            9,
            "形式工具组合",
            ("yosys", "sby", "slang", *SBY_SOLVERS, "boomer", "yowasp", "yowasp_smtbmc"),
        ),
        (12, "演示后端工具与 PDK", ("yosys", "openroad", "klayout", "netlistsvg", "pdk", "disk")),
    ):
        header = (f"### 9.5 Phase 9：{title}\n\n" if number == 9
                  else f"## 12. Phase 12：{title}\n\n")
        if report is None:
            sections.append(
                header + "状态：未探测；版本、输出、镜像 digest、PDK 组合均待实际登记。\n"
                + "探测项：" + "、".join(names) + "。\n"
            )
            continue
        payload = {"captured_at": report.captured_at.isoformat(), "isolation": report.isolation,
                   "image": report.image, "combination_verified": False,
                   "items": {name: report.items[name].model_dump(mode="json") for name in names}}
        text = json.dumps(payload, ensure_ascii=False, indent=2)
        sections.append(header + "以下仅为环境探测，不代表仿真、形式或后端通过。\n\n"
                        + "\n".join("    " + line for line in text.splitlines()) + "\n")
    return "\n".join(sections)
