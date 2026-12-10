"""独立 RTL 结构文档；保留块图行为，不接受 Workflow 节点或运行态。"""

from __future__ import annotations

import json
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator, model_validator

from app.models.rtl_bundle import logical_path, text_bundle_digest

StableId = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")]
Direction = Literal["input", "output", "inout"]


class StructureModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True, allow_inf_nan=False)


class StructurePort(StructureModel):
    id: StableId
    name: str = Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]*$", max_length=128)
    direction: Direction
    width: int = Field(ge=1, le=4096, strict=True)


class ExternalSource(StructureModel):
    path: str = Field(min_length=1, max_length=240)
    checksum: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    module: str = Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]*$", max_length=128)

    @field_validator("path")
    @classmethod
    def _path(cls, value: str) -> str:
        return logical_path(value)


class StructureBlock(StructureModel):
    id: StableId
    parent_id: StableId | None = None
    name: str = Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]*$", max_length=128)
    kind: Literal["io", "register", "mux", "fifo", "alu", "logic", "counter", "memory", "external"]
    x: float = Field(default=0, ge=-1_000_000, le=1_000_000)
    y: float = Field(default=0, ge=-1_000_000, le=1_000_000)
    width: int = Field(default=1, ge=1, le=4096, strict=True)
    depth: int | None = Field(default=None, ge=1, le=65536, strict=True)
    io_direction: Direction | None = None
    note: str = Field(default="", max_length=4000)
    ports: tuple[StructurePort, ...] = Field(default=(), max_length=256)
    collapsed: bool = Field(default=False, strict=True)
    gate: Literal["and", "or", "not", "xor", "nand", "nor"] | None = None
    configuration: dict[str, JsonValue] = Field(default_factory=dict, max_length=64)
    external_source: ExternalSource | None = None

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        for attribute in ("id", "name"):
            values = [getattr(port, attribute) for port in self.ports]
            if len(set(values)) != len(values):
                raise ValueError("块内端口 ID 或名称重复")
        if self.kind == "io" and self.io_direction is None:
            raise ValueError("IO 块必须声明方向")
        if (self.kind == "external") != (self.external_source is not None):
            raise ValueError("External Block 必须且只能由 external_source 固定来源")
        # 任意语义扩展仍受文档总配额约束；禁止 NaN/Infinity 混入摘要。
        if len(json.dumps(self.configuration, allow_nan=False).encode("utf-8")) > 8192:
            raise ValueError("块配置超过 8 KiB")
        return self


class StructureEndpoint(StructureModel):
    block: StableId
    port: StableId


class StructureNet(StructureModel):
    id: StableId
    scope_id: StableId | None = None
    source: StructureEndpoint = Field(alias="from")
    to: StructureEndpoint


class StructureCursor(StructureModel):
    block: int = Field(default=0, ge=0, le=2**53 - 1, strict=True)
    net: int = Field(default=0, ge=0, le=2**53 - 1, strict=True)


class StructureDocument(StructureModel):
    schema_version: Literal["rtl-structure@1"] = Field(default="rtl-structure@1", alias="schema")
    design_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    presence: Literal["present", "legacy_absent"] = "present"
    blocks: dict[StableId, StructureBlock] = Field(default_factory=dict, max_length=2000)
    nets: dict[StableId, StructureNet] = Field(default_factory=dict, max_length=5000)
    block_order: tuple[StableId, ...] = Field(default=(), max_length=2000)
    net_order: tuple[StableId, ...] = Field(default=(), max_length=5000)
    cursor: StructureCursor = Field(default_factory=StructureCursor)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.presence == "legacy_absent" and (self.blocks or self.nets or self.cursor != StructureCursor()):
            raise ValueError("legacy_absent 不能夹带当前画布")
        for objects, order in ((self.blocks, self.block_order), (self.nets, self.net_order)):
            if any(key != value.id for key, value in objects.items()):
                raise ValueError("结构对象索引键必须与稳定 ID 相同")
            if len(set(order)) != len(order) or set(order) != set(objects):
                raise ValueError("绘制顺序必须恰好覆盖所有对象")
        children: dict[str | None, set[str]] = {}
        for block in self.blocks.values():
            if block.parent_id is not None and block.parent_id not in self.blocks:
                raise ValueError("层级引用不存在")
            names = children.setdefault(block.parent_id, set())
            if block.name in names:
                raise ValueError("同层级块名称重复")
            names.add(block.name)
        # 迭代着色，避免 2000 级层级递归溢出，也避免每个节点重复遍历祖先。
        complete: set[str] = set()
        for start in self.blocks:
            path: set[str] = set()
            current: str | None = start
            while current is not None and current not in complete:
                if current in path:
                    raise ValueError("结构层级存在环")
                path.add(current)
                current = self.blocks[current].parent_id
            complete.update(path)
        ports = {(block.id, port.id): port for block in self.blocks.values() for port in block.ports}
        driven: set[tuple[str, str]] = set()
        for net in self.nets.values():
            source_key = (net.source.block, net.source.port)
            target_key = (net.to.block, net.to.port)
            if source_key not in ports or target_key not in ports:
                raise ValueError("连线端点不存在")
            source, target = ports[source_key], ports[target_key]
            if any(self.blocks[endpoint.block].parent_id != net.scope_id for endpoint in (net.source, net.to)):
                raise ValueError("连线不能跨越层级，必须使用对应层级的 IO 端口")
            if source_key == target_key or source.direction not in {"output", "inout"}:
                raise ValueError("连线源端口方向非法")
            if target.direction not in {"input", "inout"} or source.width != target.width:
                raise ValueError("连线方向或位宽不匹配")
            if target_key in driven:
                raise ValueError("端口不允许多驱动")
            driven.add(target_key)
        if len(self.model_dump_json(by_alias=True).encode("utf-8")) > 8 * 1024 * 1024:
            raise ValueError("结构文档超过 8 MiB")
        return self

    def payload(self) -> dict[str, JsonValue]:
        return self.model_dump(mode="json", by_alias=True)

    @property
    def document_checksum(self) -> str:
        return text_bundle_digest(self.payload())

    @property
    def semantic_checksum(self) -> str:
        payload = self.payload()
        for key in ("block_order", "net_order", "cursor"):
            payload.pop(key)
        for block in payload["blocks"].values():
            for key in ("x", "y", "collapsed", "note"):
                block.pop(key)
        return text_bundle_digest(payload)

    @classmethod
    def from_canvas(cls, *, design_id: str, document: dict[str, JsonValue] | None) -> Self:
        """显式旧 CanvasDoc schema2 转换；未知旧图拒绝而不是丢掉后冒称无图。"""
        if document is None:
            return cls(design_id=design_id, presence="legacy_absent")
        payload = dict(document)
        if payload.get("schema") != 2:
            raise ValueError("旧结构图 schema 未知，需要显式迁移")
        payload.pop("design", None)
        payload["schema"] = "rtl-structure@1"
        payload["design_id"] = design_id
        # 旧引擎忽略顺序中的无效 ID，并补齐漏项；在迁移边界固定其真实绘制顺序。
        for objects, order in (("blocks", "block_order"), ("nets", "net_order")):
            values = payload.get(objects, {})
            requested = payload.get(order, [])
            if not isinstance(values, dict) or not isinstance(requested, list):
                raise ValueError("旧画布对象索引或绘制顺序格式非法")
            if any(not isinstance(key, str) for key in requested):
                raise ValueError("旧画布绘制 ID 必须为字符串")
            ids = list(values)
            payload[order] = list(dict.fromkeys([key for key in requested if key in ids] + ids))
        return cls.model_validate(payload)
