"""测试侧最近 32 次采样与确定性失败现场；不记录测试名、路径或异常文本。"""
from __future__ import annotations

import json
import os
import re
from collections import deque
from collections.abc import Mapping
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.errors import ConfigurationError


class SignalSample(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    cycle: int = Field(ge=0)
    domain: Literal["main", "write", "read"] = "main"
    signals: dict[str, int | None]

    @model_validator(mode="after")
    def bounded(self) -> SignalSample:
        if len(self.signals) > 32:
            raise ValueError("信号数超出窗口上限")
        for name, value in self.signals.items():
            if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,47}", name):
                raise ValueError("非法信号标识")
            if value is not None and not -(2**64) <= value < 2**64:
                raise ValueError("信号值超出采样上限")
        return self


class FailureWindow(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    schema_version: Literal[1] = 1
    visibility: Literal["visible", "hidden"]
    source: Literal["test_recorder"] = "test_recorder"
    failure_kind: Literal["SIMULATION_MISMATCH", "ASSERTION"]
    samples: tuple[SignalSample, ...] = Field(max_length=32)
    failure_cycle: int = Field(ge=0)

    @model_validator(mode="after")
    def ordered(self) -> FailureWindow:
        cycles = [sample.cycle for sample in self.samples]
        if cycles != sorted(set(cycles)) or not cycles or cycles[-1] != self.failure_cycle:
            raise ValueError("失败窗口必须有序且包含失败采样")
        return self


class FailureRecorder:
    def __init__(self, signals: tuple[str, ...]) -> None:
        if not signals or len(signals) > 32 or len(set(signals)) != len(signals):
            raise ConfigurationError("采样信号清单非法")
        self.signals = signals
        self.samples: deque[SignalSample] = deque(maxlen=32)
        self.cycle = 0

    def sample(self, dut: object, *, domain: Literal["main", "write", "read"] = "main") -> None:
        values: dict[str, int | None] = {}
        for name in self.signals:
            try:
                values[name] = int(getattr(dut, name).value)
            except (AttributeError, ValueError):
                values[name] = None
        self.samples.append(SignalSample(cycle=self.cycle, domain=domain, signals=values))
        self.cycle += 1

    def check(self, actual: Mapping[str, int], expected: Mapping[str, int]) -> None:
        if dict(actual) != dict(expected):
            self.capture()
            raise AssertionError("输出与独立参考模型不一致")

    def capture(self, *, assertion: bool = False) -> None:
        location = os.environ.get("CDA_FAILURE_CONTEXT")
        if not location or not self.samples:
            return
        target = Path(location)
        if target.name != "failure_context.json" or target.parent.resolve() != Path.cwd().resolve():
            raise ConfigurationError("失败现场只能写入当前运行目录")
        visibility = os.environ.get("CDA_TEST_VISIBILITY", "hidden")
        window = FailureWindow(visibility=visibility,
            failure_kind="ASSERTION" if assertion else "SIMULATION_MISMATCH",
            samples=tuple(self.samples), failure_cycle=self.samples[-1].cycle)
        # 一个仿真包含多个用例时保留首个失败，不覆盖已有证据。
        try:
            with target.open("x", encoding="utf-8") as stream:
                json.dump(window.model_dump(mode="json"), stream, sort_keys=True,
                          ensure_ascii=False, separators=(",", ":"))
                stream.write("\n")
        except FileExistsError:
            return


def load_failure_window(path: Path) -> FailureWindow:
    if path.stat().st_size > 128 * 1024:
        raise ConfigurationError("失败现场超过大小上限")
    return FailureWindow.model_validate_json(path.read_bytes())
