"""Specification 结构化模型。

用途：承载"自然语言需求 → 结构化规格"的产物，并作为 Reference Model 与测试的唯一来源。
FIFO golden 语义必须原样写入 ``functional_requirements`` 与 ``corner_cases``（AGENTS.md）。
"""

from __future__ import annotations

import hashlib
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

PortDirection = Literal["input", "output", "inout"]
RequirementSource = Literal["user", "golden", "derived"]


class Port(BaseModel):
    """端口声明。"""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")
    direction: PortDirection
    width: int = Field(default=1, ge=1, le=4096)
    description: str = ""

    @property
    def is_scalar(self) -> bool:
        return self.width == 1

    def to_declaration(self) -> str:
        """生成 SystemVerilog 风格声明片段（供 Specification 渲染，不参与仿真）。"""
        keyword = self.direction
        if self.is_scalar:
            return f"{keyword} logic {self.name}"
        return f"{keyword} logic [{self.width - 1}:0] {self.name}"


class FunctionalRequirement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, pattern=r"^FR-[0-9]{3}$")
    statement: str = Field(min_length=1)
    source: RequirementSource = "user"


class CornerCase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, pattern=r"^CC-[0-9]{3}$")
    condition: str = Field(min_length=1)
    expected: str = Field(min_length=1)


class DesignSpec(BaseModel):
    """一份完整规格。设计名 + 版本唯一确定一份规格。"""

    model_config = ConfigDict(extra="forbid")

    design: str = Field(min_length=1, pattern=r"^[a-z][a-z0-9_]*$")
    title: str = Field(min_length=1)
    version: int = Field(default=1, ge=1)
    parameters: dict[str, int | str] = Field(default_factory=dict)
    ports: list[Port] = Field(min_length=1)
    functional_requirements: list[FunctionalRequirement] = Field(min_length=1)
    corner_cases: list[CornerCase] = Field(min_length=1)
    reset_strategy: str = ""
    clocking: str = ""

    @field_validator("ports")
    @classmethod
    def _unique_port_names(cls, ports: list[Port]) -> list[Port]:
        names = [port.name for port in ports]
        duplicated = {name for name in names if names.count(name) > 1}
        if duplicated:
            raise ValueError(f"端口名重复: {sorted(duplicated)}")
        return ports

    @field_validator("corner_cases")
    @classmethod
    def _unique_corner_ids(cls, corner_cases: list[CornerCase]) -> list[CornerCase]:
        ids = [case.id for case in corner_cases]
        duplicated = {i for i in ids if ids.count(i) > 1}
        if duplicated:
            raise ValueError(f"corner_case id 重复: {sorted(duplicated)}")
        return corner_cases

    @field_validator("functional_requirements")
    @classmethod
    def _unique_requirement_ids(
        cls, requirements: list[FunctionalRequirement]
    ) -> list[FunctionalRequirement]:
        ids = [req.id for req in requirements]
        duplicated = {i for i in ids if ids.count(i) > 1}
        if duplicated:
            raise ValueError(f"需求 id 重复: {sorted(duplicated)}")
        return requirements

    @model_validator(mode="after")
    def _check_parameter_keys(self) -> DesignSpec:
        for key in self.parameters:
            if not key.isidentifier():
                raise ValueError(f"参数名必须是合法标识符: {key!r}")
        return self

    def requirement(self, requirement_id: str) -> FunctionalRequirement:
        for req in self.functional_requirements:
            if req.id == requirement_id:
                return req
        raise KeyError(requirement_id)

    def digest(self) -> str:
        """稳定的内容指纹，用于判断规格是否变化（不放宽 checksum 语义）。"""
        payload = self.model_dump(mode="json", exclude_none=True)
        encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
        return "sha256:" + hashlib.sha256(encoded).hexdigest()


class FifoParameters(BaseModel):
    """FIFO 参数约束（DEPTH 必须为 2 的幂）。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    data_width: int = Field(default=8, ge=1, le=1024)
    depth: int = Field(default=16, ge=2, le=65536)

    @field_validator("depth")
    @classmethod
    def _power_of_two(cls, depth: int) -> int:
        if depth & (depth - 1) != 0:
            raise ValueError("DEPTH 必须为 2 的幂")
        return depth

    @property
    def pointer_width(self) -> int:
        return self.depth.bit_length() - 1

    @property
    def count_width(self) -> int:
        return self.pointer_width + 1
