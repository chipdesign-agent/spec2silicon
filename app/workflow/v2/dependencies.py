"""v2 验证依赖快照：RTL 身份独立于测试基准，未知环境不具备可比较性。

仅对显式登记的公开 Python 入口做静态导入闭包；隐藏测试只按原始字节计哈希，
不解析、不导入、不输出其源码。快照及复核均不调用 EDA、Python 子进程或网络。
"""
from __future__ import annotations

import ast
import json
from pathlib import Path
from typing import Literal, Self

from pydantic import Field, ValidationError, model_validator

from app.errors import ArtifactIntegrityError, ConfigurationError, SpecValidationError
from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind
from app.models.rtl_bundle import RTLBundle
from app.models.specification import DesignSpec
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.rtl_bundle import read_bundle
from app.verification.packages.catalog import VerificationPackage
from app.workflow.v2.contracts import (
    DesignId,
    FrozenModel,
    Identifier,
    RelativeFile,
    Sha256,
    TraceFormat,
    content_digest,
    read_repository_file,
    stable_digest,
)
from app.workflow.v2.registry import (
    DesignProfile,
    expected_test_count,
    get_design_profile,
    validate_specification,
)
from app.workflow.v2.schemas import WorkflowOptionsV2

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


def _module_paths(root: Path, module: str, *, required: bool) -> set[str]:
    """只解析 app 内普通模块和 namespace package，不执行 import。"""
    if module != "app" and not module.startswith("app."):
        return set()
    parts = module.split(".")
    stem = "/".join(parts)
    result = set()
    leaf = f"{stem}.py"
    if (root / leaf).is_file():
        result.add(leaf)
    elif not (root / stem).is_dir():
        if required:
            raise ConfigurationError("登记依赖的 Python 模块缺失", module=module)
        return set()
    for index in range(1, len(parts) + 1):
        init = "/".join(parts[:index]) + "/__init__.py"
        if (root / init).is_file():
            result.add(init)
    return result


def _python_dependencies(root: Path, path: str, source: bytes) -> set[str]:
    try:
        tree = ast.parse(source, filename=path)
    except (SyntaxError, UnicodeError, ValueError) as exc:
        raise ConfigurationError("无法构建公开 Python 依赖闭包", asset=path) from exc
    result: set[str] = set()
    if path.startswith("app/"):
        own_module = path.removesuffix(".py").replace("/", ".")
        result.update(_module_paths(root, own_module, required=True))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                result.update(_module_paths(root, alias.name, required=True))
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if node.level:
                package = path.split("/")[:-1]
                if node.level > len(package):
                    raise ConfigurationError("公开依赖的相对导入越界", asset=path)
                module = ".".join(package[:len(package) - node.level + 1] + (
                    module.split(".") if module else []
                ))
            result.update(_module_paths(root, module, required=True))
            for alias in node.names:
                if alias.name != "*":
                    result.update(_module_paths(root, f"{module}.{alias.name}", required=False))
    return result


def _snapshot_files(profile: DesignProfile, root: Path) -> tuple[FileFingerprint, ...]:
    paths: dict[str, FileRole] = {
        profile.spec_path: "specification", profile.visible.path: "visible_test",
        profile.hidden.path: "hidden_test", profile.reference_model: "reference_model",
        profile.assertions: "formal_assertions", profile.simulation_recipe: "recipe",
        profile.example_makefile: "recipe", "requirements.lock": "dependency_lock",
        "pyproject.toml": "dependency_lock",
        "app/tools/eda/cocotb_runner.py": "python_support",
        "app/workflow/v2/dependencies.py": "python_support",
    }
    paths.update((suite.path, "visible_test" if suite.visibility == "visible" else "hidden_test")
                 for suite in profile.additional_suites)
    if profile.scene_manifest is not None:
        paths[profile.scene_manifest] = "scene_manifest"
    if profile.mutation_plan is not None:
        paths[profile.mutation_plan] = "mutation_plan"
        paths.update((path, "mutation_golden") for path in profile.golden_sources)
        paths["app/verification/mutation_v2/models.py"] = "python_support"
        paths["app/tools/eda/mutation.py"] = "python_support"
    if profile.formal_manifest is not None:
        paths[profile.formal_manifest] = "formal_manifest"
        paths["app/tools/eda/sby.py"] = "python_support"
        paths["app/models/formal.py"] = "python_support"
        paths["app/tools/eda/cdc_rdc.py"] = "structure_adapter"
    paths.update((path, "driver") for path in profile.verification_support)
    paths.update((task.path, "formal_task") for task in profile.formal_tasks)
    pending = set(paths)
    captured: dict[str, FileFingerprint] = {}
    total_bytes = 0
    while pending:
        path = min(pending)
        pending.remove(path)
        if path in captured:
            continue
        if len(captured) >= MAX_FILES:
            raise ConfigurationError("依赖闭包文件数超过预算")
        data = read_repository_file(root, path)
        total_bytes += len(data)
        if total_bytes > MAX_TOTAL_BYTES:
            raise ConfigurationError("依赖闭包超过总大小预算")
        captured[path] = FileFingerprint(
            path=path, role=paths[path], checksum=content_digest(data), size_bytes=len(data),
        )
        if path.endswith(".py") and paths[path] not in {"hidden_test", "mutation_plan"}:
            for dependency in _python_dependencies(root, path, data):
                paths.setdefault(dependency, "python_support")
                if dependency not in captured:
                    pending.add(dependency)
    return tuple(captured[path] for path in sorted(captured))


def _artifact_bytes(store: ArtifactStore, ref: ArtifactRef, *, limit: int) -> bytes:
    if not 0 < ref.size_bytes <= limit:
        raise ArtifactIntegrityError("输入 Artifact 大小超出契约", uri=ref.uri)
    try:
        with store.path_of(ref).open("rb") as stream:
            data = stream.read(limit + 1)
    except OSError as exc:
        raise ArtifactIntegrityError("输入 Artifact 不可读", uri=ref.uri) from exc
    if len(data) != ref.size_bytes or content_digest(data) != ref.checksum:
        raise ArtifactIntegrityError("输入 Artifact 大小或 checksum 不一致", uri=ref.uri)
    return data


def _specification_from_artifact(store: ArtifactStore, ref: ArtifactRef) -> DesignSpec:
    try:
        return DesignSpec.model_validate_json(_artifact_bytes(store, ref, limit=256 * 1024))
    except ValidationError as exc:
        raise SpecValidationError("规格 Artifact 必须是结构化 DesignSpec JSON") from exc


def _verify_environment_identity(store: ArtifactStore, identity: EnvironmentIdentity) -> None:
    if identity.evidence is None:
        return
    data = _artifact_bytes(store, identity.evidence, limit=1024 * 1024)
    try:
        payload = json.loads(data)
    except (ValueError, UnicodeError) as exc:
        raise ArtifactIntegrityError("环境身份报告不是有效 JSON") from exc
    # 环境服务必须归档该精确载荷；时间、存储路径不参与比较身份。
    if payload != {"schema_version": 2, "identity": identity.comparison_payload()}:
        raise ArtifactIntegrityError("环境身份与归档报告不一致")


def capture_dependencies(*, profile: DesignProfile, specification: ArtifactRef, rtl: ArtifactRef,
                         options: WorkflowOptionsV2, store: ArtifactStore, root: Path,
                         environment: EnvironmentIdentity | None = None,
                         rtl_bundle: RTLBundle | None = None) -> DependencyManifest:
    """冻结本次验证资产。调用者须在每轮工具执行前后复核，并单独归档返回值。"""
    current = get_design_profile(profile.design, root=root,
                                 verification_package=profile.verification_package,
                                 parameters=profile.parameter_values)
    if current != profile:
        raise ConfigurationError("注册表已变化，不能继续原工作流")
    if specification.kind != ArtifactKind.SPEC or rtl.kind != ArtifactKind.RTL:
        raise ArtifactIntegrityError("候选 RTL 或规格 Artifact 类型错误")
    candidate_spec = _specification_from_artifact(store, specification)
    validate_specification(profile, candidate_spec, root=root)
    _artifact_bytes(store, rtl, limit=1024 * 1024)
    if rtl_bundle is not None:
        if rtl_bundle.entry != rtl or rtl_bundle.parameters != profile.parameter_values:
            raise ArtifactIntegrityError("候选工程与entry或参数不一致")
        read_bundle(store, rtl_bundle)
    identity = environment or EnvironmentIdentity()
    _verify_environment_identity(store, identity)
    files = _snapshot_files(profile, root)
    if next(item.checksum for item in files if item.path == profile.spec_path) != (
        profile.spec_checksum
    ):
        raise ConfigurationError("规格在快照期间变化")
    return DependencyManifest(
        schema_version=3 if rtl_bundle is not None or profile.verification_package != "legacy" else 2,
        verification_package=profile.verification_package,
        parameters=(
            profile.parameter_values
            if rtl_bundle is not None or profile.verification_package != "legacy"
            else None
        ),
        rtl_bundle=rtl_bundle,
        design=profile.design, profile_checksum=profile.digest(), specification=specification,
        specification_digest=candidate_spec.digest(), rtl=rtl, files=files,
        configuration=VerificationConfiguration.from_options(profile, options),
        environment=identity,
    )


def verify_dependencies(manifest: DependencyManifest, *, store: ArtifactStore, root: Path) -> None:
    """重新收集闭包，既发现修改/缺失，也发现新增的传递依赖。"""
    profile = get_design_profile(manifest.design, root=root,
                                 verification_package=manifest.verification_package,
                                 parameters=manifest.parameters)
    if ((manifest.verification_package != "legacy" or manifest.rtl_bundle is not None)
            and (manifest.parameters != profile.parameter_values
                 or manifest.rtl_bundle is None
                 or manifest.rtl_bundle.top != profile.top
                 or manifest.rtl_bundle.parameters != manifest.parameters)):
        raise ArtifactIntegrityError("新验证身份缺少匹配的完整工程及登记参数")
    unchanged = profile.digest() == manifest.profile_checksum
    if not unchanged or _snapshot_files(profile, root) != manifest.files:
        raise ConfigurationError("验证依赖已变化，禁止继续 Debug 或提升基线")
    specification = _specification_from_artifact(store, manifest.specification)
    validate_specification(profile, specification, root=root)
    if specification.digest() != manifest.specification_digest:
        raise ArtifactIntegrityError("规格语义指纹与清单不一致")
    _artifact_bytes(store, manifest.rtl, limit=1024 * 1024)
    if manifest.rtl_bundle is not None:
        read_bundle(store, manifest.rtl_bundle)
    _verify_environment_identity(store, manifest.environment)


def rebind_candidate(manifest: DependencyManifest, rtl: ArtifactRef, *, store: ArtifactStore,
                     root: Path, rtl_bundle: RTLBundle | None = None) -> DependencyManifest:
    verify_dependencies(manifest, store=store, root=root)
    if rtl.kind != ArtifactKind.RTL:
        raise ArtifactIntegrityError("新候选不是 RTL")
    _artifact_bytes(store, rtl, limit=1024 * 1024)
    if manifest.rtl_bundle is not None and rtl_bundle is None:
        raise ArtifactIntegrityError("工程候选更新不能丢弃其他文件身份")
    if rtl_bundle is not None:
        read_bundle(store, rtl_bundle)
    return DependencyManifest.model_validate({**manifest.model_dump(mode="python"),
                                              "rtl": rtl, "rtl_bundle": rtl_bundle})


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
