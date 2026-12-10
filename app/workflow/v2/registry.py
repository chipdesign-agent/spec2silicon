"""v2 工作流的注册表入口：**只做转发**，唯一实现是 :mod:`app.verification.registry`。

平台整改把注册表收敛到 ``app/verification/`` 后，这里曾留下一份 389 行的副本。
两份 ``DesignProfile``/``get_design_profile`` 各自计算 digest，导致同一个设计在
"v2 依赖快照"和"v3 验证计划"里被判成两个不同的 profile（``注册表已变化``）。
保留本模块只是为了不改动 v2 各处的 import 路径，行为一律以统一注册表为准。

只转发公开名字；不在这里新增契约、不缓存、不做参数预处理。
"""
from __future__ import annotations

from app.verification.registry import (
    ClockDomain,
    DesignProfile,
    FormalTask,
    ParameterContract,
    PortContract,
    TestSuite,
    design_display_metadata,
    expected_test_count,
    get_design_profile,
    load_registered_spec,
    registered_formal_tasks,
    supported_designs,
    validate_specification,
)

__all__ = [
    "ClockDomain",
    "DesignProfile",
    "FormalTask",
    "ParameterContract",
    "PortContract",
    "TestSuite",
    "design_display_metadata",
    "expected_test_count",
    "get_design_profile",
    "load_registered_spec",
    "registered_formal_tasks",
    "supported_designs",
    "validate_specification",
]
