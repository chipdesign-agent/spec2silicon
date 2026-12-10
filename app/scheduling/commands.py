"""服务端作业命令登记（C 批）：客户端只能选名字，不能提交任意 argv。"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from app.errors import ConfigurationError, InvalidRequestError, ToolNotInstalledError
from app.runtime.whitelist import CONTAINER_ARG_PATTERN
from app.verification.registry import expected_test_count

#: 部署时登记的命令表；未配置即没有任何可执行命令（fail closed）。
COMMANDS_ENV = "CDA_JOB_COMMANDS"
MAX_COMMANDS = 32
MAX_ARGV = 32
MAX_ARG_CHARS = 256
COMMAND_NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,31}$")


@dataclass(frozen=True)
class JobCommand:
    """一条已登记命令：名字可由客户端选择，argv 只能来自部署配置。"""

    name: str
    argv: tuple[str, ...]
    design: str | None = None


class JobCommandPolicy:
    """把"客户端选择的命令名"解析为服务端批准的 argv。"""

    def __init__(
        self, commands: Mapping[str, Sequence[str] | Mapping[str, object]] | None = None
    ) -> None:
        table: dict[str, JobCommand] = {}
        for raw_name, definition in (commands or {}).items():
            name = str(raw_name).strip()
            design = None
            raw_argv = definition
            if isinstance(definition, Mapping):
                if set(definition) - {"argv", "design"}:
                    raise ConfigurationError("命令定义包含未知字段", command=name)
                design = definition.get("design")
                if not isinstance(design, str):
                    raise ConfigurationError("仿真命令必须指定登记设计", command=name)
                expected_test_count(design, "visible")
                simulation_argv = ["python", "-m", "app.tools.eda.job_simulation", "--design", design]
                raw_argv = definition.get("argv", simulation_argv)
                if raw_argv != simulation_argv:
                    raise ConfigurationError("登记仿真必须使用固定快照入口", command=name)
            if not COMMAND_NAME_PATTERN.match(name):
                raise ConfigurationError("命令名非法", command=name)
            if not isinstance(raw_argv, (list, tuple)) or not raw_argv:
                raise ConfigurationError("命令 argv 必须是非空数组", command=name)
            if len(raw_argv) > MAX_ARGV:
                raise ConfigurationError("命令 argv 过长", command=name, limit=MAX_ARGV)
            argv: list[str] = []
            for item in raw_argv:
                if not isinstance(item, str) or not item or len(item) > MAX_ARG_CHARS:
                    raise ConfigurationError("命令参数非法", command=name)
                if not CONTAINER_ARG_PATTERN.match(item):
                    raise ConfigurationError("命令参数包含不允许的字符", command=name)
                argv.append(item)
            table[name] = JobCommand(name=name, argv=tuple(argv), design=design)
        if len(table) > MAX_COMMANDS:
            raise ConfigurationError("登记的命令过多", limit=MAX_COMMANDS)
        self._table = table

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> JobCommandPolicy:
        source = os.environ if env is None else env
        raw = (source.get(COMMANDS_ENV) or "").strip()
        if not raw:
            return cls({})
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ConfigurationError(
                f"{COMMANDS_ENV} 必须是 JSON 对象", env=COMMANDS_ENV
            ) from exc
        if not isinstance(parsed, dict):
            raise ConfigurationError(f"{COMMANDS_ENV} 必须是 JSON 对象", env=COMMANDS_ENV)
        return cls(parsed)

    def names(self) -> tuple[str, ...]:
        return tuple(sorted(self._table))

    def approved_payload(
        self, name: str, *, stage: str, params: Mapping[str, object]
    ) -> dict[str, object]:
        """API 与 Worker 同源批准负载；期望计数由登记设计决定，客户端不能覆盖。"""
        command = self.command_for(name)
        selected = dict(params)
        if command.design is not None and selected:
            raise InvalidRequestError("登记仿真不接受请求级参数覆盖")
        body: dict[str, object] = {
            "command": name, "stage": stage, "argv": list(command.argv),
            "params": selected, "workdir": "/", "mounts": [],
        }
        if command.design is not None:
            body["simulation"] = {
                "design": command.design,
                "expected_tests": expected_test_count(command.design, "visible"),
            }
        return body

    def argv_for(self, name: str) -> tuple[str, ...]:
        return self.command_for(name).argv

    def command_for(self, name: str) -> JobCommand:
        """未登记命令一律 NOT_INSTALLED，不静默降级为任意命令。"""

        candidate = (name or "").strip()
        if not COMMAND_NAME_PATTERN.match(candidate):
            raise InvalidRequestError("命令名非法", command=name)
        command = self._table.get(candidate)
        if command is None:
            raise ToolNotInstalledError(
                "该命令未在部署配置中登记，无法执行", command=candidate
            )
        return command


__all__ = [
    "COMMANDS_ENV",
    "COMMAND_NAME_PATTERN",
    "MAX_ARGV",
    "JobCommand",
    "JobCommandPolicy",
]
