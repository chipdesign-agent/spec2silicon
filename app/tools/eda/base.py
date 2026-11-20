"""EDA 适配器基类。

职责边界（AGENTS.md）：所有 EDA 交互只存在于 ``app/tools/eda/``，LangGraph Node 不得直接调工具。

本阶段（Phase 1）落地的是"探测 + 版本门禁"：探测结论必须来自真实命令输出，
缺失即 ``NOT_INSTALLED``，版本不足即 ``UNSUPPORTED``，许可证异常即 ``LICENSE_UNAVAILABLE``。
"""

from __future__ import annotations

import re
from abc import ABC, abstractmethod

from app.errors import LicenseUnavailableError, ToolNotInstalledError, UnsupportedToolError
from app.models.enums import ToolStatus
from app.models.execution import ExecutionResult
from app.models.results import ToolProbe, VersionParts
from app.observability.logging import get_logger
from app.runtime.process import ProcessExecutor

logger = get_logger("tools.eda")

_LICENSE_HINTS = ("license", "licence", "no such feature", "checkout failed")

#: 输出里的第一处 ``x.y[.z]``；**匹配到的原文就是工具自己报的版本串**
_VERSION_TOKEN_RE = re.compile(r"\d+\.\d+(?:\.\d+)?")


class EDAAdapter(ABC):
    """所有 EDA 工具适配器的公共骨架。"""

    tool: str = ""
    version_command: str = ""

    def __init__(self, executor: ProcessExecutor, *, minimum_version: VersionParts | None = None):
        if not self.tool or not self.version_command:
            raise ValueError(f"{type(self).__name__} 必须声明 tool 与 version_command")
        self._executor = executor
        self._minimum_version = minimum_version
        self._cached: ToolProbe | None = None

    # ------------------------------------------------------------------ 探测

    def probe(self, *, refresh: bool = False) -> ToolProbe:
        if self._cached is not None and not refresh:
            return self._cached
        if not self._executor.is_available(self.version_command):
            probe = ToolProbe(
                tool=self.tool,
                status=ToolStatus.NOT_INSTALLED,
                detail=f"`{self.version_command}` 对应的可执行文件不在 PATH 中",
            )
            self._cached = probe
            logger.warning("tool not installed", extra={"tool": self.tool})
            return probe

        result = self._executor.run(self.version_command)
        probe = self._interpret(result)
        self._cached = probe
        logger.info(
            "tool probed",
            extra={"tool": self.tool, "status": probe.status.value, "version": probe.version},
        )
        return probe

    def _interpret(self, result: ExecutionResult) -> ToolProbe:
        """默认解释：退出码 0 且能解析出版本才算 OK。"""
        executable = result.argv[0] if result.argv else None
        if result.exit_code != 0 or result.timed_out:
            lowered = result.combined_output.lower()
            if any(hint in lowered for hint in _LICENSE_HINTS):
                return ToolProbe(
                    tool=self.tool,
                    status=ToolStatus.LICENSE_UNAVAILABLE,
                    executable=executable,
                    raw_output=result.combined_output,
                    detail="版本命令输出中包含许可证错误信息",
                )
            return ToolProbe(
                tool=self.tool,
                status=ToolStatus.ERROR,
                executable=executable,
                raw_output=result.combined_output,
                detail=f"版本命令失败：exit={result.exit_code} timed_out={result.timed_out}",
            )

        output = result.combined_output
        version = self.parse_version(output)
        if version is None:
            return ToolProbe(
                tool=self.tool,
                status=ToolStatus.ERROR,
                executable=executable,
                raw_output=output,
                detail="无法从输出中解析版本号",
            )
        return self._check_version(
            executable=executable,
            version=version,
            raw_output=output,
        )

    def _check_version(
        self, *, executable: str | None, version: str, raw_output: str
    ) -> ToolProbe:
        if self._minimum_version is not None:
            parsed = VersionParts.parse(version)
            if parsed is None:
                return ToolProbe(
                    tool=self.tool,
                    status=ToolStatus.ERROR,
                    executable=executable,
                    version=version,
                    raw_output=raw_output,
                    detail="版本号不可解析，无法做最低版本判定",
                )
            if parsed < self._minimum_version:
                return ToolProbe(
                    tool=self.tool,
                    status=ToolStatus.UNSUPPORTED,
                    executable=executable,
                    version=version,
                    raw_output=raw_output,
                    detail=(
                        f"版本 {version} 低于最低要求 {self._minimum_version}"
                        f"（比较时按 {parsed}）"
                    ),
                )
        return ToolProbe(
            tool=self.tool,
            status=ToolStatus.OK,
            executable=executable,
            version=version,
            raw_output=raw_output,
        )

    def parse_version(self, output: str) -> str | None:
        """取输出中第一处 ``x.y[.z]`` 的**原文**。子类可覆盖为更精确的解析。

        不做 ``x.y.z`` 归一化：``5.050`` 就是 ``5.050``，写进 COMPAT/报告时与工具
        自己的输出逐字对应；需要比较时再由 :class:`VersionParts` 切分。
        """
        match = _VERSION_TOKEN_RE.search(output or "")
        return None if match is None else match.group(0)

    # ------------------------------------------------------------------ 门禁

    def require_available(self) -> ToolProbe:
        """工具不可用时抛对应异常，供上层映射为 RunStatus。"""
        probe = self.probe()
        if probe.status is ToolStatus.OK:
            return probe
        if probe.status is ToolStatus.NOT_INSTALLED:
            raise ToolNotInstalledError(probe.detail or "工具未安装", tool=self.tool)
        if probe.status is ToolStatus.LICENSE_UNAVAILABLE:
            raise LicenseUnavailableError(probe.detail or "许可证不可用", tool=self.tool)
        raise UnsupportedToolError(probe.detail or "工具不可用", tool=self.tool)

    @abstractmethod
    def describe(self) -> str:
        """一句话说明本适配器在本阶段负责什么（用于环境报告）。"""
