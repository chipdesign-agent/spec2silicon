"""增强验证包静态目录；登记能力不是工具安装或执行结论。"""
from __future__ import annotations

from typing import Literal

from app.errors import InvalidRequestError

VerificationPackage = Literal["legacy", "enhanced-v1"]
DESIGNS = ("fifo", "async_fifo", "apb", "uart", "spi", "axi_lite")
DEFAULT_PARAMETERS: dict[str, dict[str, int]] = {
    "fifo": {"DATA_WIDTH": 8, "DEPTH": 16},
    "async_fifo": {"DATA_WIDTH": 8, "DEPTH": 16},
    "uart": {"BIT_CYCLES": 868}, "apb": {}, "spi": {}, "axi_lite": {}, "aqx86_soc": {},
}
PARAMETER_VALUES: dict[str, dict[str, tuple[int, ...]]] = {
    "fifo": {"DATA_WIDTH": (8,), "DEPTH": (16,)},
    "async_fifo": {"DATA_WIDTH": (8, 16), "DEPTH": (4, 16, 32)},
    "uart": {"BIT_CYCLES": (16, 868)}, "apb": {}, "spi": {}, "axi_lite": {}, "aqx86_soc": {},
}
PUBLIC_SCENES = ("data", "boundary", "timing", "backpressure", "configuration", "reset")
PRIVATE_SCENES = ("private_01", "private_02", "private_03")


def select_parameters(design: str, package: str, parameters: dict[str, int] | None) -> dict[str, int]:
    if design == "aster_rv32im" and package == "legacy" and (parameters is None or parameters == {}):
        return {}
    if design not in DEFAULT_PARAMETERS or package not in {"legacy", "enhanced-v1"}:
        raise InvalidRequestError("未登记设计或验证包", design=design, package=package)
    result = dict(DEFAULT_PARAMETERS[design] if parameters is None else parameters)
    if set(result) != set(DEFAULT_PARAMETERS[design]) or any(type(value) is not int for value in result.values()):
        raise InvalidRequestError("参数名称或类型不符合登记契约")
    if package == "legacy" and result != DEFAULT_PARAMETERS[design]:
        raise InvalidRequestError("legacy验证包参数固定；其他组合需要enhanced-v1")
    for key, value in result.items():
        if value not in PARAMETER_VALUES[design][key]:
            raise InvalidRequestError("参数组合未登记", parameter=key, value=value)
    return result


def suite_count(design: str, visibility: str, package: str = "legacy",
                parameters: dict[str, int] | None = None) -> int:
    selected = select_parameters(design, package, parameters)
    if visibility not in {"visible", "hidden"}:
        raise InvalidRequestError("测试可见性未登记")
    legacy = (7 if visibility == "visible" else 3) if design == "fifo" else 1
    if package == "legacy":
        return legacy
    added = len(PUBLIC_SCENES) if visibility == "visible" else len(PRIVATE_SCENES)
    return added + (legacy if selected == DEFAULT_PARAMETERS[design] else 0)


def enhanced_tasks(design: str) -> tuple[str, ...]:
    if design not in DESIGNS:
        raise InvalidRequestError("设计未登记")
    return tuple(f"{design}_enhanced_{suffix}" for suffix in ("safety", "integrity", "reachability"))


def formal_depth(design: str, parameters: dict[str, int]) -> int:
    if design == "uart":
        return 12 * parameters["BIT_CYCLES"] + 8
    return {"fifo": 64, "async_fifo": 128, "apb": 64, "axi_lite": 128, "spi": 320}[design]
