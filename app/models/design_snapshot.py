"""设计快照身份与哈希基线（P0-A：纯模型，不触库、不走 IO）。

口径的唯一来源是 ``docs/design-management-architecture.md`` §5.5 与
``docs/design-revision-and-snapshot-design.md`` §2：改算法先改文档，再改这里。

两级配置（这是本模块存在的理由）：

- **设计级**（进 ``snapshot_hash``）：文件树、参数、声明端口、约束、
  ``design_configuration``（verification_package / synthesis / formal）；
- **运行级**（只进 ``run_config_hash``）：seed、timeout、waves、阶段开关、
  工具链、资源档位。

路径安全、限额与 canonical JSON 全部复用 ``app.models.rtl_bundle``，不另写一套。
"""

from __future__ import annotations

import hashlib
import re
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator, model_validator

from app.models.artifacts import CHECKSUM_PREFIX, ArtifactRef, normalize_checksum
from app.models.rtl_bundle import (
    _IDENTIFIER,
    MAX_BUNDLE_BYTES,
    MAX_BUNDLE_FILES,
    MAX_SOURCE_BYTES,
    LogicalFile,
    _check_layout,
    _check_suffix,
    logical_path,
    text_bundle_digest,
)

SNAPSHOT_SCHEMA_VERSION = 1
MAX_DECLARED_PORTS = 256
MAX_PARAMETER_RANGE = 2**31

_DESIGN_ID_RE = r"^[0-9a-f]{32}$"
_DESIGN_KEY_RE = r"^[A-Za-z0-9][A-Za-z0-9._:-]*$"
_PACKAGE_RE = r"^[a-z0-9][a-z0-9._-]*$"
_NAME_RE = r"^[A-Za-z0-9][A-Za-z0-9._-]*$"
_TARGET_RE = r"^[A-Za-z0-9][A-Za-z0-9._@-]*$"

#: ``ArtifactRef`` 参与哈希的八个字段；``created_at``/``phase``/``duplicate_of`` 必须剔除。
ARTIFACT_IDENTITY_FIELDS = (
    "run_id",
    "name",
    "version",
    "filename",
    "checksum",
    "size_bytes",
    "media_type",
    "kind",
)


def text_digest(text: str) -> str:
    """单文件内容摘要（L1），与 ``ArtifactStore.put_text`` 的 checksum 完全同源。"""
    return CHECKSUM_PREFIX + hashlib.sha256(text.encode("utf-8")).hexdigest()


def artifact_identity(ref: ArtifactRef) -> dict[str, object]:
    """八字段投影：去掉 ``created_at``/``phase``/``duplicate_of``。

    直接 ``model_dump()`` 会让"同内容不同时刻重传"得到不同哈希，内容寻址随之失效。
    """
    return {
        "run_id": ref.run_id,
        "name": ref.name,
        "version": ref.version,
        "filename": ref.filename,
        "checksum": ref.checksum,
        "size_bytes": ref.size_bytes,
        "media_type": ref.media_type,
        "kind": ref.kind.value,
    }


class SnapshotModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class DeclaredPort(SnapshotModel):
    """显式声明的端口。只来自 spec 声明，禁止由 parser 或正则从 RTL 反推。"""

    name: str = Field(pattern=_IDENTIFIER)
    direction: Literal["input", "output", "inout"]
    width: StrictInt = Field(default=1, ge=1, le=4096)


class SnapshotFile(SnapshotModel):
    """identity 里的文件条目：只有路径、角色、字节数与摘要，不含 ArtifactRef。"""

    path: LogicalFile
    role: Literal["source", "header"] = "source"
    size_bytes: StrictInt = Field(ge=1, le=MAX_SOURCE_BYTES)
    file_digest: str

    @field_validator("path")
    @classmethod
    def _safe_path(cls, value: str) -> str:
        return logical_path(value)

    @field_validator("file_digest")
    @classmethod
    def _normalized_digest(cls, value: str) -> str:
        return normalize_checksum(value)

    @model_validator(mode="after")
    def _typed_source(self) -> Self:
        _check_suffix(self.path, self.role)
        return self


class ConstraintDigest(SnapshotModel):
    """约束只以 (name, kind, digest) 进哈希；正文 ArtifactRef 属于 manifest 元数据。"""

    name: str = Field(min_length=1, max_length=120, pattern=_NAME_RE)
    kind: Literal["sva", "sdc", "spec", "other"] = "other"
    digest: str

    @field_validator("digest")
    @classmethod
    def _normalized_digest(cls, value: str) -> str:
        return normalize_checksum(value)


class SynthesisConfig(SnapshotModel):
    target: str = Field(default="generic", max_length=64, pattern=_NAME_RE)
    clock_period_ns: StrictInt = Field(default=10, ge=1, le=100_000)


class FormalConfig(SnapshotModel):
    mode: Literal["bmc", "prove", "cover"] = "bmc"
    depth: StrictInt = Field(default=20, ge=1, le=10_000)
    tasks: tuple[str, ...] = Field(default=(), max_length=MAX_BUNDLE_FILES)

    @field_validator("tasks")
    @classmethod
    def _task_names(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        for name in value:
            if not re.fullmatch(_NAME_RE, name):
                raise ValueError("formal 任务名非法")
        if len(set(value)) != len(value):
            raise ValueError("formal 任务名重复")
        return value


class DesignConfiguration(SnapshotModel):
    """设计级配置：换 ``verification_package`` 等于换验证契约，因此进 ``snapshot_hash``。"""

    verification_package: str = Field(min_length=1, max_length=32, pattern=_PACKAGE_RE)
    synthesis: SynthesisConfig | None = None
    formal: FormalConfig | None = None


class ToolchainProfile(SnapshotModel):
    """运行级工具链声明。``observed=False`` 表示"声明过，未实测"。"""

    execution_target: str = Field(default="default@verilator", max_length=96, pattern=_TARGET_RE)
    tool_bindings_digest: str | None = None
    declared_versions: dict[str, str | None] = Field(default_factory=dict)
    observed: bool = False

    @field_validator("tool_bindings_digest")
    @classmethod
    def _normalized_digest(cls, value: str | None) -> str | None:
        return None if value is None else normalize_checksum(value)


class SimulationOverrides(SnapshotModel):
    seed: StrictInt = Field(default=1, ge=0, le=2**32 - 1)
    #: 上限与 ``WorkflowOptionsV2.timeout_s`` 对齐（7200）：夹紧到更小的值会让
    #: “超时不同”的两次运行得到同一个 ``config_hash``。
    timeout_s: StrictInt = Field(default=120, ge=1, le=7200)
    waves: bool = False
    coverage: bool = False
    assertions: Literal["enabled", "disabled"] = "enabled"
    testbench: Literal["cocotb"] = "cocotb"


class RunConfigOverrides(SnapshotModel):
    """运行级覆盖：只进 ``config_hash``，**绝不**影响 ``snapshot_hash``。"""

    simulation: SimulationOverrides = Field(default_factory=SimulationOverrides)
    enabled_eda_stages: tuple[Literal["sim", "synth", "coverage", "mutation", "formal"], ...] = ("sim",)
    execution_target: str | None = Field(default=None, max_length=96, pattern=_TARGET_RE)
    resource_profile: Literal["small", "medium", "large"] | None = None
    llm_mode: Literal["live", "record", "replay"] | None = None
    toolchain: ToolchainProfile | None = None

    @field_validator("enabled_eda_stages")
    @classmethod
    def _unique_stages(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not value:
            raise ValueError("至少要启用一个 EDA 阶段")
        if len(set(value)) != len(value):
            raise ValueError("EDA 阶段重复")
        return value

    def payload(self) -> dict[str, object]:
        """规范化后的哈希输入：阶段集合排序，保证与提交顺序无关。"""
        return {
            "simulation": self.simulation.model_dump(mode="json"),
            "enabled_eda_stages": sorted(self.enabled_eda_stages),
            "execution_target": self.execution_target,
            "resource_profile": self.resource_profile,
            "llm_mode": self.llm_mode,
            "toolchain": None if self.toolchain is None else self.toolchain.model_dump(mode="json"),
        }


class DesignSnapshotIdentity(SnapshotModel):
    """会被 ``snapshot_hash`` 覆盖的唯一对象；其余一切都是元数据或派生值。"""

    schema_version: Literal[1] = SNAPSHOT_SCHEMA_VERSION
    design_id: str = Field(pattern=_DESIGN_ID_RE)
    design_key: str = Field(min_length=1, max_length=160, pattern=_DESIGN_KEY_RE)
    top_module: str = Field(pattern=_IDENTIFIER)
    entry_file: LogicalFile
    include_dirs: tuple[str, ...] = Field(default=(".",), max_length=MAX_BUNDLE_FILES)
    parameters: dict[str, StrictInt] = Field(default_factory=dict)
    declared_ports: tuple[DeclaredPort, ...] | None = None
    files: tuple[SnapshotFile, ...] = Field(min_length=1, max_length=MAX_BUNDLE_FILES)
    compile_order: tuple[str, ...] = Field(min_length=1)
    constraints: tuple[ConstraintDigest, ...] = Field(default=(), max_length=MAX_BUNDLE_FILES)
    design_configuration: DesignConfiguration

    @field_validator("entry_file")
    @classmethod
    def _entry_path(cls, value: str) -> str:
        return logical_path(value)

    @field_validator("compile_order")
    @classmethod
    def _order_paths(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        for path in value:
            logical_path(path)
        return value

    @field_validator("declared_ports")
    @classmethod
    def _ports_bound(cls, value: tuple[DeclaredPort, ...] | None) -> tuple[DeclaredPort, ...] | None:
        if value is None:
            return None
        if not value:
            raise ValueError("未声明端口请用 None，不能用空元组")
        if len(value) > MAX_DECLARED_PORTS:
            raise ValueError(f"declared_ports 超过上限 {MAX_DECLARED_PORTS}")
        return value

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        # SnapshotFile 提供 path/role，与 BundleFile 同形，可复用同一套布局校验。
        _check_layout(self.files, self.entry_file, self.include_dirs)  # type: ignore[arg-type]
        if sum(item.size_bytes for item in self.files) > MAX_BUNDLE_BYTES:
            raise ValueError("设计快照总内容超过8 MiB")
        if any(not re.fullmatch(_IDENTIFIER, key) for key in self.parameters):
            raise ValueError("编译参数名称非法")
        if any(not -MAX_PARAMETER_RANGE <= value < MAX_PARAMETER_RANGE for value in self.parameters.values()):
            raise ValueError("编译参数超过32位整数范围")
        sources = {item.path for item in self.files if item.role == "source"}
        if len(set(self.compile_order)) != len(self.compile_order):
            raise ValueError("compile_order 存在重复项")
        if set(self.compile_order) != sources:
            raise ValueError("compile_order 必须恰好覆盖全部 source 文件")
        if self.declared_ports is not None:
            names = [port.name for port in self.declared_ports]
            if len(set(names)) != len(names):
                raise ValueError("declared_ports 存在同名端口")
        constraint_names = [item.name for item in self.constraints]
        if len(set(constraint_names)) != len(constraint_names):
            raise ValueError("constraints 存在同名约束")
        formal = self.design_configuration.formal
        if formal is not None:
            unknown = set(formal.tasks) - set(constraint_names)
            if unknown:
                raise ValueError(f"formal.tasks 引用了不存在的约束: {sorted(unknown)}")
        return self

    def files_payload(self) -> list[dict[str, object]]:
        """四字段投影，按 ``path.casefold()`` 升序；``files_digest`` 的唯一输入。"""
        ordered = sorted(self.files, key=lambda item: item.path.casefold())
        return [
            {
                "path": item.path,
                "role": item.role,
                "size_bytes": item.size_bytes,
                "file_digest": item.file_digest,
            }
            for item in ordered
        ]

    def identity_payload(self) -> dict[str, object]:
        """``snapshot_hash`` 的唯一输入。

        只有 ``files`` 由服务端重排（文档 §2.3）；``include_dirs``/``declared_ports``/
        ``constraints``/``compile_order`` 保留提交顺序——顺序本身可能是语义（端口顺序、
        编译顺序），不能在哈希里"抹平"。
        """
        return {
            "schema_version": self.schema_version,
            "design_id": self.design_id,
            "design_key": self.design_key,
            "top_module": self.top_module,
            "entry_file": self.entry_file,
            "include_dirs": list(self.include_dirs),
            "parameters": dict(self.parameters),
            "declared_ports": (
                None if self.declared_ports is None else [port.model_dump(mode="json") for port in self.declared_ports]
            ),
            "files": self.files_payload(),
            "compile_order": list(self.compile_order),
            "constraints": [item.model_dump(mode="json") for item in self.constraints],
            "design_configuration": self.design_configuration.model_dump(mode="json"),
        }

    @property
    def files_digest(self) -> str:
        return text_bundle_digest({"files": self.files_payload()})

    @property
    def design_config_hash(self) -> str:
        return text_bundle_digest(
            {
                "parameters": dict(self.parameters),
                "design_configuration": self.design_configuration.model_dump(mode="json"),
            }
        )

    @property
    def snapshot_hash(self) -> str:
        return text_bundle_digest(self.identity_payload())

    def run_config_hash(self, overrides: RunConfigOverrides | None = None) -> str:
        """run 级配置哈希：同 revision 换 seed / 换工具链只改这里。"""
        resolved = overrides if overrides is not None else RunConfigOverrides()
        return text_bundle_digest(
            {"design_config_hash": self.design_config_hash, "run_overrides": resolved.payload()}
        )

    def manifest_payload(self) -> dict[str, object]:
        """manifest = identity + 派生值 + 元数据。

        后四项（``limits`` 等）**不参与哈希**，写入方只需追加 ``files[].artifact``。
        """
        return {
            **self.identity_payload(),
            "snapshot_hash": self.snapshot_hash,
            "files_digest": self.files_digest,
            "design_config_hash": self.design_config_hash,
            "limits": {
                "max_files": MAX_BUNDLE_FILES,
                "max_source_bytes": MAX_SOURCE_BYTES,
                "max_total_bytes": MAX_BUNDLE_BYTES,
            },
        }
