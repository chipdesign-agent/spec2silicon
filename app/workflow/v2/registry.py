"""六个已登记设计的 v2 装配契约；不导入或执行测试、参考模型和 RTL。"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Literal, Self

import yaml
from pydantic import Field, StrictInt, StrictStr, ValidationError, model_validator

from app.errors import ConfigurationError, InvalidRequestError, SpecValidationError
from app.models.specification import DesignSpec
from app.workflow.v2.contracts import (
    DesignId,
    FrozenModel,
    Identifier,
    RelativeFile,
    Sha256,
    Visibility,
    content_digest,
    read_repository_file,
    stable_digest,
)


class PortContract(FrozenModel):
    name: Identifier
    direction: Literal["input", "output", "inout"]
    width: int = Field(ge=1, le=4096, strict=True)


class ParameterContract(FrozenModel):
    name: Identifier
    value: StrictInt | StrictStr


class ClockDomain(FrozenModel):
    name: Literal["main", "write", "read"]
    clock: Identifier
    edge: Literal["posedge"] = "posedge"
    reset: Identifier
    reset_active: Literal[0, 1]
    reset_timing: Literal["synchronous", "asynchronous"]


class TestSuite(FrozenModel):
    __test__ = False
    visibility: Visibility
    path: RelativeFile
    module: Identifier
    expected_tests: int = Field(ge=1, le=64, strict=True)


class FormalTask(FrozenModel):
    name: Identifier
    path: RelativeFile
    mode: Literal["bmc", "prove", "cover"]
    depth: int = Field(ge=1, strict=True)
    engine: Literal["smtbmc z3"] = "smtbmc z3"


class DesignProfile(FrozenModel):
    schema_version: Literal[2] = 2
    design: DesignId
    top: Identifier
    level: Literal["L0", "L1", "L2", "L3", "L4"]
    spec_path: RelativeFile
    spec_checksum: Sha256
    golden_rtl: RelativeFile
    ports: tuple[PortContract, ...] = Field(min_length=1)
    parameters: tuple[ParameterContract, ...] = ()
    clocks: tuple[ClockDomain, ...] = Field(min_length=1)
    visible: TestSuite
    hidden: TestSuite
    reference_model: RelativeFile
    verification_support: tuple[RelativeFile, ...] = ()
    assertions: RelativeFile
    formal_tasks: tuple[FormalTask, ...] = Field(min_length=1)
    public_signals: tuple[Identifier, ...] = Field(min_length=1, max_length=32)
    simulation_recipe: RelativeFile = "app/tools/eda/simulation.mk"
    example_makefile: RelativeFile

    @model_validator(mode="after")
    def coherent(self) -> Self:
        ports = {port.name: port for port in self.ports}
        if len(ports) != len(self.ports):
            raise ValueError("注册端口重复")
        if self.top != self.design:
            raise ValueError("当前验证包只支持同名顶层")
        for values in (
            [p.name for p in self.parameters], [c.name for c in self.clocks],
            [c.clock for c in self.clocks], [t.name for t in self.formal_tasks],
            list(self.public_signals), list(self.verification_support),
        ):
            if len(values) != len(set(values)):
                raise ValueError("注册清单包含重复项")
        for domain in self.clocks:
            for signal in (domain.clock, domain.reset):
                if signal not in ports or (ports[signal].direction, ports[signal].width) != (
                    "input", 1,
                ):
                    raise ValueError("时钟与复位必须对应标量输入端口")
        if self.visible.visibility != "visible" or self.hidden.visibility != "hidden":
            raise ValueError("测试包可见性错配")
        if self.visible.path == self.hidden.path:
            raise ValueError("公开与隐藏测试不能引用同一文件")
        allowed = set(ports) | ({"count", "wr_ptr", "rd_ptr"} if self.design == "fifo" else set())
        if not set(self.public_signals) <= allowed:
            raise ValueError("公开信号超出已登记接口")
        return self

    def digest(self) -> str:
        return stable_digest(self.model_dump(mode="json"))

    def suite(self, visibility: Visibility) -> TestSuite:
        if visibility not in {"visible", "hidden"}:
            raise InvalidRequestError("未登记测试可见性")
        return self.visible if visibility == "visible" else self.hidden


@dataclass(frozen=True)
class _Registration:
    level: Literal["L0", "L1", "L2", "L3", "L4"]
    clocks: tuple[ClockDomain, ...]
    parameters: tuple[tuple[str, int], ...] = ()
    visible_tests: int = 1
    hidden_tests: int = 1
    formal_modes: tuple[tuple[Literal["bmc", "prove", "cover"], int], ...] = (("bmc", 32),)
    drivers: tuple[str, ...] = ("app/verification/drivers.py",)


def _clock(clock: str, reset: str, *, domain: Literal["main", "write", "read"] = "main",
           active: Literal[0, 1] = 1, asynchronous: bool = False) -> ClockDomain:
    return ClockDomain(
        name=domain, clock=clock, reset=reset, reset_active=active,
        reset_timing="asynchronous" if asynchronous else "synchronous",
    )


_REGISTRY = MappingProxyType({
    "fifo": _Registration(
        level="L0", clocks=(_clock("clk", "rst"),),
        parameters=(("DATA_WIDTH", 8), ("DEPTH", 16)), visible_tests=7, hidden_tests=3,
        formal_modes=(("bmc", 24), ("prove", 32), ("cover", 48)), drivers=(),
    ),
    "async_fifo": _Registration(
        level="L1", clocks=(
            _clock("wclk", "wrst", domain="write", asynchronous=True),
            _clock("rclk", "rrst", domain="read", asynchronous=True),
        ), parameters=(("DATA_WIDTH", 8), ("DEPTH", 16)), formal_modes=(("bmc", 64),),
    ),
    "apb": _Registration(
        level="L2", clocks=(_clock("PCLK", "PRESETn", active=0, asynchronous=True),),
    ),
    "uart": _Registration(
        level="L3", clocks=(_clock("clk", "rst"),), parameters=(("BIT_CYCLES", 868),),
        formal_modes=(("bmc", 64),), drivers=("app/verification/serial_drivers.py",),
    ),
    "spi": _Registration(
        level="L3", clocks=(_clock("clk", "rst"),), formal_modes=(("bmc", 64),),
        drivers=("app/verification/serial_drivers.py",),
    ),
    "axi_lite": _Registration(
        level="L4", clocks=(_clock("ACLK", "ARESETn", active=0, asynchronous=True),),
    ),
})


def supported_designs() -> tuple[str, ...]:
    return tuple(_REGISTRY)


def expected_test_count(design: str, visibility: str) -> int:
    if design not in _REGISTRY or visibility not in {"visible", "hidden"}:
        raise InvalidRequestError("未登记设计或测试集")
    item = _REGISTRY[design]
    return item.visible_tests if visibility == "visible" else item.hidden_tests


def registered_formal_tasks(design: str) -> tuple[str, ...]:
    if design not in _REGISTRY:
        raise InvalidRequestError("未登记设计")
    return tuple(f"{design}_{mode}" for mode, _ in _REGISTRY[design].formal_modes)


def _root(root: Path | None) -> Path:
    return Path(__file__).resolve().parents[3] if root is None else root.resolve()


def _read_spec(data: bytes) -> DesignSpec:
    try:
        return DesignSpec.model_validate(yaml.safe_load(data))
    except (yaml.YAMLError, UnicodeError, ValidationError) as exc:
        raise SpecValidationError("注册规格未通过结构化校验") from exc


def get_design_profile(design: str, *, root: Path | None = None) -> DesignProfile:
    """按需读取固定规格；未知设计不尝试拼接路径，也不回退到 FIFO。"""
    if design not in _REGISTRY:
        raise InvalidRequestError("未登记设计", design=design)
    registered = _REGISTRY[design]
    example = f"examples/{design}"
    spec_path = f"{example}/spec.yaml"
    data = read_repository_file(_root(root), spec_path, limit=256 * 1024)
    spec = _read_spec(data)
    if spec.design != design or spec.parameters != dict(registered.parameters):
        raise SpecValidationError("规格与已登记设计或固定参数不一致", design=design)
    # bool 在 Python 中等于 0/1，不能借此成为可接受的硬件参数。
    if any(type(value) is not int for value in spec.parameters.values()):
        raise SpecValidationError("已登记参数必须是整数", design=design)
    signals = tuple(port.name for port in spec.ports)
    if design == "fifo":
        signals += ("count", "wr_ptr", "rd_ptr")
    return DesignProfile(
        design=design, top=design, level=registered.level, spec_path=spec_path,
        spec_checksum=content_digest(data), golden_rtl=f"{example}/rtl/{design}.sv",
        ports=tuple(PortContract(name=p.name, direction=p.direction, width=p.width)
                    for p in spec.ports),
        parameters=tuple(ParameterContract(name=k, value=v)
                         for k, v in sorted(spec.parameters.items())),
        clocks=registered.clocks,
        visible=TestSuite(visibility="visible", path=f"{example}/verification/{design}_test.py",
                          module=f"{design}_test", expected_tests=registered.visible_tests),
        hidden=TestSuite(visibility="hidden",
                         path=f"{example}/verification_hidden/{design}_hidden_test.py",
                         module=f"{design}_hidden_test", expected_tests=registered.hidden_tests),
        reference_model=f"app/models/reference/{design}_model.py",
        verification_support=registered.drivers, assertions=f"{example}/formal/{design}_sva.sv",
        formal_tasks=tuple(FormalTask(
            name=f"{design}_{mode}", path=f"{example}/formal/{design}_{mode}.sby",
            mode=mode, depth=depth,
        ) for mode, depth in registered.formal_modes),
        public_signals=signals, example_makefile=f"{example}/Makefile",
    )


def load_registered_spec(profile: DesignProfile, *, root: Path | None = None) -> DesignSpec:
    data = read_repository_file(_root(root), profile.spec_path, limit=256 * 1024)
    if content_digest(data) != profile.spec_checksum:
        raise ConfigurationError("规格在注册后发生变化", design=profile.design)
    return _read_spec(data)


def validate_specification(profile: DesignProfile, candidate: DesignSpec, *,
                           root: Path | None = None) -> DesignSpec:
    """文件和 LLM 规格共用边界；未知行为不通过保留旧条目并追加新条目绕过。"""
    try:
        candidate = DesignSpec.model_validate(candidate.model_dump(mode="json"))
    except ValidationError as exc:
        raise SpecValidationError("候选规格未通过结构化校验") from exc
    baseline = load_registered_spec(profile, root=root)
    for name in ("design", "version", "parameters", "reset_strategy", "clocking"):
        if stable_digest(getattr(candidate, name)) != stable_digest(getattr(baseline, name)):
            raise SpecValidationError("规格超出已登记验证契约，需要澄清", field=name)
    actual_ports = {p.name: (p.direction, p.width) for p in candidate.ports}
    expected_ports = {p.name: (p.direction, p.width) for p in baseline.ports}
    if actual_ports != expected_ports:
        raise SpecValidationError("端口与已登记验证契约不一致", field="ports")
    for name in ("functional_requirements", "corner_cases"):
        actual = {item.id: item.model_dump(mode="json") for item in getattr(candidate, name)}
        expected = {item.id: item.model_dump(mode="json") for item in getattr(baseline, name)}
        if actual != expected:
            raise SpecValidationError("固定行为不能删除、改写或扩充", field=name)
    return candidate
