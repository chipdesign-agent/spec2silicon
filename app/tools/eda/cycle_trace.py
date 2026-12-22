"""周期轨迹契约（schema 2）；与 ``FailureWindow`` v1 分文件、分契约。

为什么是两套契约而不是一套：``SignalSample`` 只有一个 ``signals`` 桶，装不下
"这一拍驱动了什么 / 这一拍观测到什么"的二分。把周期轨迹塞进 v1 必须扩字段，
等于用契约层破坏换取文件层干净，得不偿失。因此：

* ``CDA_FAILURE_CONTEXT`` / ``failure_context.json`` / ``schema_version: 1`` 归
  :class:`~app.tools.eda.failure_window.FailureRecorder`，字段与不变式一律不动；
* ``CDA_CYCLE_TRACE`` / ``cycle_trace.json`` / ``schema_version: 2`` 归周期轨迹
  生产者，本模块是唯一读者。

``source`` 如实标识生产者，不允许互相冒名：``cycle_bench`` 是增强包的
:class:`~app.verification.packages.drivers.CycleBench`；``cycle_driver`` 是 legacy
逐周期驱动（``app/verification/drivers.py`` 与 fifo 测试台自带的 ``Checker``）经
:class:`~app.verification.cycle_recorder.CycleTraceRecorder` 写出的轨迹。两者写同一
个文件名、同一套不变式，但来源不同，判读侧不得把它们混为一谈。

``cycle`` 是测试侧自检的自增序号，**不是波形时间**：drive() 的预沿检查与 step()
的后沿检查天然落在同一序号，所以这里只要求非递减，不要求严格递增。任何把序号
换算成 VCD 时间的尝试都没有依据，本契约不提供、也不暗示这种能力。
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.errors import ConfigurationError

#: 生产与消费两侧共用的落盘文件名；两侧都按这个名字把门，防止再退化为同文件冲突。
CYCLE_TRACE_FILENAME = "cycle_trace.json"
#: 与 CycleBench.history 的 deque(maxlen=...) 一致。
CYCLE_RECORD_LIMIT = 32
#: 单条记录里输入/观测各自的信号数上限，与 v1 的 ``SignalSample`` 对齐。
SIGNAL_LIMIT = 32
#: 解析前的文件大小闸门，与 ``load_failure_window`` 对齐。
SIZE_LIMIT = 128 * 1024

_SIGNAL_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,47}")


def _check_signals(values: dict[str, int], label: str) -> None:
    if len(values) > SIGNAL_LIMIT:
        raise ValueError(f"{label}信号数超出上限")
    for name, value in values.items():
        if not _SIGNAL_NAME.fullmatch(name):
            raise ValueError("非法信号标识")
        if not -(2**64) <= value < 2**64:
            raise ValueError("信号值超出采样上限")


class CycleRecord(BaseModel):
    """一个自检周期：inputs 与 observed 保持二分，不得合并成单一采样。"""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    cycle: int = Field(ge=0)
    inputs: dict[str, int]
    observed: dict[str, int]

    @model_validator(mode="after")
    def bounded(self) -> CycleRecord:
        _check_signals(self.inputs, "输入")
        _check_signals(self.observed, "观测")
        return self


class CycleTrace(BaseModel):
    """一次失败时的最近 32 条周期记录；不记录测试名、路径或异常文本。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    #: 无默认值：缺字段就是非法输入，不允许靠默认值混过去。
    schema_version: Literal[2]
    #: 生产者身份：增强包 CycleBench 与 legacy 逐周期驱动必须如实区分，不得互相冒名。
    source: Literal["cycle_bench", "cycle_driver"]
    visibility: Literal["visible", "hidden"]
    cycles: tuple[CycleRecord, ...] = Field(min_length=1, max_length=CYCLE_RECORD_LIMIT)
    failure_cycle: int = Field(ge=0)

    @model_validator(mode="after")
    def ordered(self) -> CycleTrace:
        cycles = [record.cycle for record in self.cycles]
        if cycles != sorted(cycles):
            raise ValueError("周期轨迹必须按 cycle 非递减")
        if cycles[-1] != self.failure_cycle:
            raise ValueError("周期轨迹必须以失败周期结尾")
        return self


def load_cycle_trace(path: Path) -> CycleTrace:
    """严格解析周期轨迹；任何不一致都抛错，不降级为"看起来能用"。"""
    if path.stat().st_size > SIZE_LIMIT:
        raise ConfigurationError("周期轨迹超过大小上限")
    return CycleTrace.model_validate_json(path.read_bytes())
