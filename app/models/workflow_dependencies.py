"""验证依赖清单的中立数据模型；不捕获文件、不读取存储、不执行工具。"""
from __future__ import annotations

from typing import Literal, Self

from pydantic import Field, model_validator

from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind
from app.models.rtl_bundle import RTLBundle
from app.models.workflow_contracts import (
    DesignId,
    FrozenModel,
    Identifier,
    RelativeFile,
    Sha256,
    TraceFormat,
    stable_digest,
)
from app.models.workflow_report_v2 import WorkflowOptionsV2
from app.verification.packages.catalog import VerificationPackage
from app.verification.registry import DesignProfile, expected_test_count

FileRole = Literal[
    "specification", "visible_test", "hidden_test", "reference_model", "driver",
    "formal_assertions", "formal_task", "recipe", "dependency_lock", "python_support", "scene_manifest",
    "mutation_plan", "mutation_golden", "formal_manifest", "structure_adapter",
]
MAX_FILES = 512
MAX_TOTAL_BYTES = 32 * 1024 * 1024
_REQUIRED_TOOLS = frozenset({
    "verilator", "cocotb", "make", "cxx", "python_host", "python_eda", "pydantic",
})


class FileFingerprint(FrozenModel):
    path: RelativeFile
    role: FileRole
    checksum: Sha256
    size_bytes: int = Field(ge=0, le=16 * 1024 * 1024, strict=True)


class ToolIdentity(FrozenModel):
    name: Identifier
    version_output: str = Field(min_length=1, max_length=16384)

    @model_validator(mode="after")
    def nonblank(self) -> Self:
        if not self.version_output.strip():
            raise ValueError("工具版本输出不能为空白")
        return self


class EnvironmentIdentity(FrozenModel):
    """由后续确定性探测服务注入；缺字段表示未知，绝不自动触发探测。"""

    isolation: Literal["unknown", "none", "docker"] = "unknown"
    platform: str | None = Field(default=None, min_length=1, max_length=128)
    tools: tuple[ToolIdentity, ...] = Field(default=(), max_length=32)
    image_digest: Sha256 | None = None
    python_packages_checksum: Sha256 | None = None
    evidence: ArtifactRef | None = None

    @model_validator(mode="after")
    def coherent(self) -> Self:
        names = [tool.name for tool in self.tools]
        if len(names) != len(set(names)):
            raise ValueError("工具身份重复")
        if self.isolation != "docker" and self.image_digest is not None:
            raise ValueError("非 Docker 环境不能借用镜像身份")
        if self.evidence is not None and self.evidence.kind != ArtifactKind.ENVIRONMENT:
            raise ValueError("环境身份必须引用环境报告")
        return self

    @property
    def complete(self) -> bool:
        return (
            self.isolation != "unknown" and bool(self.platform and self.platform.strip())
            and {tool.name for tool in self.tools} >= _REQUIRED_TOOLS
            and self.python_packages_checksum is not None and self.evidence is not None
            and (self.isolation != "docker" or self.image_digest is not None)
        )

    def comparison_payload(self) -> dict[str, object]:
        return {
            "isolation": self.isolation, "platform": self.platform,
            "tools": {tool.name: tool.version_output for tool in self.tools},
            "image_digest": self.image_digest,
            "python_packages_checksum": self.python_packages_checksum,
        }


class VerificationConfiguration(FrozenModel):
    seed: int = Field(ge=0, le=2_147_483_647, strict=True)
    timeout_s: float = Field(gt=0, le=7200, allow_inf_nan=False)
    trace_format: TraceFormat
    coverage: bool = Field(strict=True)
    assertions: bool = Field(strict=True)
    visible_tests: int = Field(ge=1, strict=True)
    hidden_tests: int = Field(ge=1, strict=True)

    @classmethod
    def from_options(cls, profile: DesignProfile, options: WorkflowOptionsV2) -> Self:
        return cls(
            seed=options.seed, timeout_s=options.timeout_s, trace_format=options.trace_format,
            coverage=options.coverage, assertions=options.assertions,
            visible_tests=profile.visible.expected_tests,
            hidden_tests=profile.hidden.expected_tests,
        )


class DependencyManifest(FrozenModel):
    schema_version: Literal[2, 3] = 2
    design: DesignId
    verification_package: VerificationPackage = "legacy"
    parameters: dict[str, int] | None = None
    rtl_bundle: RTLBundle | None = None
    profile_checksum: Sha256
    specification: ArtifactRef
    specification_digest: Sha256
    rtl: ArtifactRef
    files: tuple[FileFingerprint, ...] = Field(min_length=1, max_length=MAX_FILES)
    configuration: VerificationConfiguration
    environment: EnvironmentIdentity = Field(default_factory=EnvironmentIdentity)

    @model_validator(mode="after")
    def coherent(self) -> Self:
        if self.schema_version == 2 and (self.rtl_bundle is not None or self.verification_package != "legacy"):
            raise ValueError("新工程身份必须使用依赖清单版本3")
        if self.rtl_bundle is not None and self.rtl_bundle.entry != self.rtl:
            raise ValueError("清单entry与工程不一致")
        if self.rtl.kind != ArtifactKind.RTL or self.specification.kind != ArtifactKind.SPEC:
            raise ValueError("依赖清单的 RTL/规格引用类型错配")
        paths = [item.path for item in self.files]
        if paths != sorted(set(paths)):
            raise ValueError("依赖文件必须按路径排序且不能重复")
        if sum(item.size_bytes for item in self.files) > MAX_TOTAL_BYTES:
            raise ValueError("依赖快照超过总大小预算")
        roles = {item.role for item in self.files}
        required = {"specification", "visible_test", "hidden_test", "reference_model", "recipe"}
        if not required <= roles:
            raise ValueError("依赖清单缺少必要验证资产")
        counts = (
            expected_test_count(self.design, "visible", self.verification_package),
            expected_test_count(self.design, "hidden", self.verification_package),
        )
        if (self.configuration.visible_tests, self.configuration.hidden_tests) != counts:
            raise ValueError("依赖清单的计数与注册表不一致")
        return self

    @property
    def verification_digest(self) -> str:
        """不含 RTL、run_id、存储位置、时间；资产与环境的变化仍会改变指纹。"""
        extra = ({} if self.schema_version == 2 else {
            "verification_package": self.verification_package, "parameters": self.parameters,
        })
        return stable_digest({
            **extra,
            "schema_version": self.schema_version, "design": self.design,
            "profile_checksum": self.profile_checksum,
            "specification_digest": self.specification_digest,
            "files": [item.model_dump(mode="json") for item in self.files],
            "configuration": self.configuration.model_dump(mode="json"),
            "environment": self.environment.comparison_payload(),
        })

    @property
    def candidate_digest(self) -> str:
        return stable_digest({"verification": self.verification_digest,
                              "rtl": self.rtl_bundle.digest if self.rtl_bundle else self.rtl.checksum})


def compare_dependencies(left: DependencyManifest, right: DependencyManifest) -> Literal[
    "COMPARABLE", "DESIGN_MISMATCH", "ENVIRONMENT_UNKNOWN", "VERIFICATION_CHANGED",
]:
    if left.design != right.design:
        return "DESIGN_MISMATCH"
    if not left.environment.complete or not right.environment.complete:
        return "ENVIRONMENT_UNKNOWN"
    if left.verification_digest != right.verification_digest:
        return "VERIFICATION_CHANGED"
    return "COMPARABLE"


__all__ = [
    "DependencyManifest", "EnvironmentIdentity", "FileFingerprint", "FileRole", "MAX_FILES",
    "MAX_TOTAL_BYTES", "ToolIdentity", "VerificationConfiguration", "compare_dependencies",
]
