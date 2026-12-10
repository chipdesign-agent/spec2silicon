"""本机 Simulator 探测与统一执行链阶段探测。

两个探测都只在被显式调用时才工作，并且**永远不把「没探测到」说成「能跑」**：

* :func:`host_simulators` 回答「这个仿真器二进制在宿主 PATH 上找不找得到」。
  它不能证明任何一次仿真成功，也不覆盖 scratch 容器镜像里的工具链——那由
  ``unified_scratch_image_id`` 固定，属于运行期事实，不由宿主探测背书；
* :func:`managed_stages` 回答「当前服务实际启用的受管工作流覆盖到哪些阶段」，
  来源是 :mod:`app.workflow.unified.profiles` 的登记，而不是前端传来的字符串。

任何异常（白名单缺项、PATH 读不到）都收敛成 ``None`` = 未知，交给上层降级为
``unknown``，绝不回落到「假设已安装」（红线 1/7/9）。同一份探测函数必须同时喂给
Simulator Profile 服务与 Verify 预检服务，否则两边会给出互相矛盾的能力结论。
"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from typing import Protocol

from app.errors import CommandNotAllowedError, ToolNotInstalledError
from app.observability.logging import get_logger
from app.runtime.env import with_eda_on_path
from app.runtime.process import PASSTHROUGH_ENV, ProcessExecutor
from app.runtime.whitelist import CommandRegistry
from app.runtime.workspace import repository_root

LOGGER = get_logger(__name__)

#: simulator → 白名单命令键。没有登记探测键的仿真器不参与探测，调用方因此拿到
#: 「未知」而不是「没装」——把无法证实的事说成否定结论，同样是伪造。
SIMULATOR_PROBE_COMMANDS: Mapping[str, str] = {
    "icarus": "iverilog.version",
    "verilator": "verilator.version",
}

#: ``() -> 可用仿真器名单``；``None`` 表示探测本身没做成。
SimulatorProbe = Callable[[], list[str] | None]


class WorkflowSource(Protocol):
    """能给出已启用受管工作流的对象（:class:`ManagedRunSubmission`）。"""

    def workflows(self) -> tuple: ...  # type: ignore[type-arg]


def _default_executor() -> ProcessExecutor:
    """按现有入口的约定构造执行器：只透传白名单环境变量，EDA bin 前置到 PATH。"""

    base = {key: os.environ[key] for key in PASSTHROUGH_ENV if key in os.environ}
    return ProcessExecutor(
        CommandRegistry(), base_env=with_eda_on_path(base), default_cwd=repository_root()
    )


def host_simulators(executor: ProcessExecutor | None = None) -> list[str] | None:
    """逐个做 ``which`` 级探测；单个工具探测异常就让整次结论退回未知。

    返回 ``[]`` 是有效结论（本机确实一个都没装），因此不能与「探测失败」混用：
    命令键未登记（白名单里根本没有这个探测项）时返回 ``None``，
    因为那说明本次探测覆盖不全，不能拿剩下几个的结果当真。
    """

    try:
        source = _default_executor() if executor is None else executor
    except Exception as exc:  # noqa: BLE001 - 执行器都构造不出来，只能算未知
        LOGGER.warning("simulator probe executor unavailable", extra={"error": type(exc).__name__})
        return None
    found: list[str] = []
    for simulator, key in sorted(SIMULATOR_PROBE_COMMANDS.items()):
        try:
            source.resolve_executable(key)
        except CommandNotAllowedError:
            LOGGER.warning("simulator probe command not whitelisted", extra={"simulator": simulator})
            return None
        except ToolNotInstalledError:
            continue  # 二进制不在 PATH：这是一个真实的否定结论
        found.append(simulator)
    return found


def managed_stages(source: WorkflowSource) -> list[str]:
    """受管工作流真实覆盖的阶段名；没配 advanced 镜像时自然少三个阶段。"""

    kinds: set[str] = set()
    for workflow in source.workflows():
        kinds.update(str(stage.kind.value) for stage in workflow.stages)
    return sorted(kinds)


def stage_probe(source: WorkflowSource) -> Callable[[], list[str]]:
    """把阶段探测包成惰性函数：装配期不读工作流，请求期才算。"""

    def probe() -> list[str]:
        return managed_stages(source)

    return probe


__all__ = [
    "SIMULATOR_PROBE_COMMANDS",
    "SimulatorProbe",
    "WorkflowSource",
    "host_simulators",
    "managed_stages",
    "stage_probe",
]
