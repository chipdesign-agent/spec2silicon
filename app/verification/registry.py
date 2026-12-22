"""六个已登记设计的验证装配契约；不导入或执行测试、参考模型和 RTL。"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Literal, Self

import yaml
from pydantic import Field, StrictInt, StrictStr, ValidationError, model_validator

from app.errors import ConfigurationError, InvalidRequestError, SpecValidationError
from app.models.specification import DesignSpec
from app.models.workflow_contracts import (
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
from app.verification.packages.catalog import (
    DEFAULT_PARAMETERS,
    PRIVATE_SCENES,
    PUBLIC_SCENES,
    VerificationPackage,
    enhanced_tasks,
    select_parameters,
)
from app.verification.packages.formal import RegisteredFormalTask
from app.verification.packages.formal import registered_formal_tasks as enhanced_formal_manifest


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
    test_ids: tuple[Identifier, ...] = ()

    @model_validator(mode="after")
    def identifiers_match_count(self) -> Self:
        if self.test_ids and (
            len(self.test_ids) != self.expected_tests
            or len(set(self.test_ids)) != self.expected_tests
        ):
            raise ValueError("suite 的实际 test 标识必须唯一且与预期计数一致")
        return self


class FormalTask(FrozenModel):
    name: Identifier
    path: RelativeFile
    mode: Literal["bmc", "prove", "cover"]
    depth: int = Field(ge=1, strict=True)
    engine: Literal["smtbmc z3"] = "smtbmc z3"
    manifest: RegisteredFormalTask | None = None


class DesignProfile(FrozenModel):
    schema_version: Literal[2] = 2
    verification_package: VerificationPackage = "legacy"
    additional_suites: tuple[TestSuite, ...] = ()
    scene_manifest: RelativeFile | None = None
    mutation_plan: RelativeFile | None = None
    formal_manifest: RelativeFile | None = None
    design: DesignId
    top: Identifier
    level: Literal["L0", "L1", "L2", "L3", "L4"]
    spec_path: RelativeFile
    spec_checksum: Sha256
    golden_rtl: RelativeFile
    golden_sources: tuple[RelativeFile, ...] = ()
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
        excluded = (
            {"verification_package", "additional_suites", "scene_manifest",
             "golden_sources", "mutation_plan", "formal_manifest"}
                    if self.verification_package == "legacy" else set())
        payload = self.model_dump(mode="json", exclude=excluded)
        if self.verification_package == "legacy":
            for key in ("visible", "hidden"):
                payload[key].pop("test_ids", None)
            for task in payload["formal_tasks"]:
                task.pop("manifest", None)
        return stable_digest(payload)

    @property
    def parameter_values(self) -> dict[str, int]:
        return {item.name: int(item.value) for item in self.parameters}

    def suites(self, visibility: Visibility) -> tuple[TestSuite, ...]:
        return (self.suite(visibility), *(suite for suite in self.additional_suites
                                         if suite.visibility == visibility))

    def suite(self, visibility: Visibility) -> TestSuite:
        if visibility not in {"visible", "hidden"}:
            raise InvalidRequestError("未登记测试可见性")
        return self.visible if visibility == "visible" else self.hidden


@dataclass(frozen=True)
class _Registration:
    level: Literal["L0", "L1", "L2", "L3", "L4"]
    clocks: tuple[ClockDomain, ...]
    # 展示字段不进入 DesignProfile.digest；源码变更仍可能改变依赖闭包指纹，不重写历史身份。
    display_name: str | None = None
    summary: str | None = None
    difficulty: Literal["beginner", "basic", "intermediate", "advanced"] | None = None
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
        display_name="FIFO", summary="Synchronous FIFO with a registered output.", difficulty="beginner",
        level="L0", clocks=(_clock("clk", "rst"),),
        parameters=(("DATA_WIDTH", 8), ("DEPTH", 16)), visible_tests=7, hidden_tests=3,
        formal_modes=(("bmc", 24), ("prove", 32), ("cover", 48)), drivers=(),
    ),
    "async_fifo": _Registration(
        display_name="Asynchronous FIFO",
        summary="FIFO crossing independent read and write clock domains.",
        difficulty="basic", level="L1", clocks=(
            _clock("wclk", "wrst", domain="write", asynchronous=True),
            _clock("rclk", "rrst", domain="read", asynchronous=True),
        ), parameters=(("DATA_WIDTH", 8), ("DEPTH", 16)), formal_modes=(("bmc", 64),),
    ),
    "apb": _Registration(
        display_name="APB", summary="APB peripheral interface.", difficulty="intermediate",
        level="L2", clocks=(_clock("PCLK", "PRESETn", active=0, asynchronous=True),),
    ),
    "uart": _Registration(
        display_name="UART", summary="UART serial interface.", difficulty="advanced",
        level="L3", clocks=(_clock("clk", "rst"),), parameters=(("BIT_CYCLES", 868),),
        formal_modes=(("bmc", 64),), drivers=("app/verification/serial_drivers.py",),
    ),
    "spi": _Registration(
        display_name="SPI", summary="SPI serial interface.", difficulty="advanced",
        level="L3", clocks=(_clock("clk", "rst"),), formal_modes=(("bmc", 64),),
        drivers=("app/verification/serial_drivers.py",),
    ),
    "axi_lite": _Registration(
        display_name="AXI-Lite", summary="AXI-Lite peripheral interface.", difficulty="advanced",
        level="L4", clocks=(_clock("ACLK", "ARESETn", active=0, asynchronous=True),),
    ),
})


def supported_designs() -> tuple[str, ...]:
    return tuple(_REGISTRY)


def design_display_metadata(design: str) -> dict[str, str | None]:
    """只返回注册表展示字段；缺失回退到 id，不重写验证契约。"""
    item = _REGISTRY.get(design)
    return {
        "display_name": item.display_name if item and item.display_name else design,
        "summary": item.summary if item and item.summary else design,
        "difficulty": item.difficulty if item else None,
    }


def expected_test_count(design: str, visibility: str, verification_package: str = "legacy") -> int:
    if design not in _REGISTRY or visibility not in {"visible", "hidden"}:
        raise InvalidRequestError("未登记设计或测试集")
    if verification_package == "enhanced-v1":
        return 6 if visibility == "visible" else 3
    if verification_package != "legacy":
        raise InvalidRequestError("未登记验证包")
    item = _REGISTRY[design]
    return item.visible_tests if visibility == "visible" else item.hidden_tests


_ASTER_VISIBLE = TestSuite(
    visibility="visible", path="examples/aster_rv32im/verification/test_aster.py",
    module="test_aster", expected_tests=2,
    test_ids=("forwarding_memory_and_branch", "multiply_divide_edges"),
)
_AQX86_TRACE_VISIBLE = TestSuite(
    visibility="visible", path="examples/aqx86_soc/verification/test_aqx86_trace.py",
    module="test_aqx86_trace", expected_tests=1,
    test_ids=("debug_pc_reset_idle_and_nop_trace",),
)


def managed_simulation_designs() -> tuple[str, ...]:
    return (*supported_designs(), "aster_rv32im", "aqx86_soc")


def managed_visible_test_count(design: str) -> int:
    if design == "aster_rv32im":
        return _ASTER_VISIBLE.expected_tests
    if design == "aqx86_soc":
        return _AQX86_TRACE_VISIBLE.expected_tests
    return expected_test_count(design, "visible")


def managed_visible_suite(design: str, *, root: Path) -> tuple[str, TestSuite]:
    if design == "aster_rv32im":
        return "examples/aster_rv32im/Makefile", _ASTER_VISIBLE
    if design == "aqx86_soc":
        return "examples/aqx86_soc/Makefile", _AQX86_TRACE_VISIBLE
    profile = get_design_profile(design, root=root)
    return profile.example_makefile, profile.visible


def registered_formal_tasks(design: str, verification_package: str = "legacy") -> tuple[str, ...]:
    if design not in _REGISTRY:
        raise InvalidRequestError("未登记设计")
    if verification_package == "enhanced-v1":
        return enhanced_tasks(design)
    if verification_package != "legacy":
        raise InvalidRequestError("未登记验证包")
    return tuple(f"{design}_{mode}" for mode, _ in _REGISTRY[design].formal_modes)


def _root(root: Path | None) -> Path:
    return Path(__file__).resolve().parents[3] if root is None else root.resolve()


def _read_spec(data: bytes) -> DesignSpec:
    try:
        return DesignSpec.model_validate(yaml.safe_load(data))
    except (yaml.YAMLError, UnicodeError, ValidationError) as exc:
        raise SpecValidationError("注册规格未通过结构化校验") from exc


def get_design_profile(design: str, *, root: Path | None = None,
                       verification_package: VerificationPackage = "legacy",
                       parameters: dict[str, int] | None = None) -> DesignProfile:
    """按需读取固定规格；未知设计不尝试拼接路径，也不回退到 FIFO。"""
    if design not in _REGISTRY:
        raise InvalidRequestError("未登记设计", design=design)
    selected = select_parameters(design, verification_package, parameters)
    registered = _REGISTRY[design]
    example = f"examples/{design}"
    if verification_package == "enhanced-v1":
        baseline = get_design_profile(design, root=root)
        package = f"{example}/verification_packages/enhanced_v1"
        data = read_repository_file(_root(root), f"{package}/spec.yaml", limit=256 * 1024)
        spec = _instantiate_spec(_read_spec(data), selected)
        formal_manifest = enhanced_formal_manifest(design, selected)
        suites = ((baseline.visible, baseline.hidden)
                  if selected == DEFAULT_PARAMETERS[design] else ())
        values = baseline.model_dump(mode="python")
        values.update(
            verification_package=verification_package, spec_path=f"{package}/spec.yaml",
            mutation_plan="app/verification/mutation_v2/catalog.py",
            formal_manifest="app/verification/packages/formal.py",
            spec_checksum=content_digest(data), golden_rtl=f"{package}/rtl/{design}.sv",
            golden_sources=(f"{package}/rtl/{design}.sv",),
            parameters=tuple(ParameterContract(name=k, value=v) for k, v in sorted(selected.items())),
            ports=tuple(PortContract(name=p.name, direction=p.direction, width=p.width) for p in spec.ports),
            visible=TestSuite(visibility="visible", path=f"{package}/verification/{design}_enhanced_test.py",
                              module=f"{design}_enhanced_test", expected_tests=6,
                              test_ids=tuple(f"test_{scene}" for scene in PUBLIC_SCENES)),
            hidden=TestSuite(visibility="hidden",
                             path=f"{package}/verification_hidden/{design}_enhanced_hidden_test.py",
                             module=f"{design}_enhanced_hidden_test", expected_tests=3,
                             test_ids=PRIVATE_SCENES),
            additional_suites=suites, reference_model=f"app/verification/packages/{design}_model.py",
            verification_support=("app/verification/packages/collector.py",
                                  "app/verification/packages/drivers.py",
                                  "app/verification/packages/catalog.py",
                                  "app/verification/packages/scenes.py",
                                  f"app/verification/packages/{design}_cases.py"),
            scene_manifest=f"{package}/scenes.json", assertions=f"{package}/formal/{design}_sva.sv",
            formal_tasks=tuple(FormalTask(name=task.id, path=task.template,
                                         mode=task.mode, depth=task.depth, manifest=task)
                               for task in formal_manifest),
        )
        return DesignProfile.model_validate(values)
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


def _instantiate_spec(template: DesignSpec, parameters: dict[str, int]) -> DesignSpec:
    payload = template.model_dump(mode="json")
    payload["parameters"] = parameters
    if template.design == "async_fifo":
        for port in payload["ports"]:
            if port["name"] in {"din", "dout"}:
                port["width"] = parameters["DATA_WIDTH"]
    return DesignSpec.model_validate(payload)


def load_registered_spec(profile: DesignProfile, *, root: Path | None = None) -> DesignSpec:
    data = read_repository_file(_root(root), profile.spec_path, limit=256 * 1024)
    if content_digest(data) != profile.spec_checksum:
        raise ConfigurationError("规格在注册后发生变化", design=profile.design)
    spec = _read_spec(data)
    return (_instantiate_spec(spec, profile.parameter_values)
            if profile.verification_package == "enhanced-v1" else spec)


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


__all__ = [
    "ClockDomain", "DesignProfile", "FormalTask", "ParameterContract", "PortContract", "TestSuite",
    "design_display_metadata", "expected_test_count", "get_design_profile", "load_registered_spec",
    "registered_formal_tasks", "supported_designs", "validate_specification",
]
