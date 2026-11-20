"""v2 工程导出：把一次运行的可审计内容打包成只读快照。

边界（不夸大）：

* 归档是**审计快照**，不是"解压即可独立运行"的工程。示例测试台通过
  ``Path(__file__).resolve().parents[3]`` 从仓库根导入 ``app.models.reference``，
  ``scripts/check_results.py`` 也依赖 ``app.*``；这两点都写进 ``README.txt``，
  不靠改名或复制来假装自包含；
* 只导出**注册表登记**的公开资产；隐藏测试三重排除（路径相等、包含
  ``verification_hidden`` 段、文件名以 ``_hidden_test.py`` 结尾），命中任一即拒绝；
* 只有 ``status == PASSED`` 且 ``simulation_status == PASSED`` 才生成 verified 包；
  其余一律 diagnostic 包，并在 ``diagnostic/DIAGNOSTIC.json`` 里如实写明原因；
* 归档排他创建（``xb`` / zipfile ``x``）并固定成员时间戳，重复导出不会覆盖历史。
"""
from __future__ import annotations

import hashlib
import json
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Literal

from app.errors import ConfigurationError
from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind
from app.runtime.workspace import scratch_root
from app.storage.artifact_store import ArtifactStore
from app.workflow.v2.contracts import content_digest, read_repository_file
from app.workflow.v2.registry import DesignProfile, get_design_profile
from app.workflow.v2.schemas import StageResultV2, WorkflowReportV2

#: 导出目录的环境变量覆盖（默认 ``scratch/v2-exports/<run_id>/``）
EXPORT_DIR_ENV = "CHIPDESIGN_V2_EXPORT_DIR"
#: 单文件上限：导出是给审计看的文本与 JSON，不接受大二进制。
MAX_EXPORT_BYTES = 4 * 1024 * 1024
#: 固定成员时间戳：同一内容重复打包得到相同字节序列。
ZIP_DATE = (1980, 1, 1, 0, 0, 0)

PackageKind = Literal["verified", "diagnostic"]


@dataclass(frozen=True)
class ExportEntry:
    """一个待写入归档的成员；``archive_path`` 是 POSIX 相对路径。"""

    archive_path: str
    data: bytes


@dataclass(frozen=True)
class ExportResult:
    """导出结果：归档 Artifact 引用 + 磁盘路径 + 包性质。"""

    ref: ArtifactRef
    archive: Path
    package: PackageKind
    files: tuple[str, ...]


def _archive_path(value: str) -> str:
    """校验成员路径：POSIX 相对、无空段、无穿越、无反斜杠。"""
    if not value or len(value) > 240 or "\\" in value or value.startswith("/"):
        raise ConfigurationError("导出成员路径必须是受控的 POSIX 相对路径", path=value)
    parts = PurePosixPath(value).parts
    if any(part in {"", ".", ".."} for part in parts) or ":" in value:
        raise ConfigurationError("导出成员路径包含穿越或非法片段", path=value)
    return value


def _hidden_reason(profile: DesignProfile, relative: str) -> str | None:
    normalized = relative.replace("\\", "/")
    if normalized == profile.hidden.path:
        return "注册表中登记的隐藏测试"
    if "verification_hidden" in normalized.split("/"):
        return "位于 verification_hidden 目录"
    if normalized.rsplit("/", 1)[-1].endswith("_hidden_test.py"):
        return "文件名为隐藏测试"
    return None


def _repository_entry(
    root: Path, profile: DesignProfile, relative: str, target: str
) -> ExportEntry:
    reason = _hidden_reason(profile, relative)
    if reason is not None:
        raise ConfigurationError("拒绝把隐藏测试打进导出包", asset=relative, reason=reason)
    data = read_repository_file(root, relative, limit=MAX_EXPORT_BYTES)
    return ExportEntry(_archive_path(target), data)


def _artifact_entry(
    store: ArtifactStore, ref: ArtifactRef, target: str, *, label: str
) -> ExportEntry:
    if ref.size_bytes > MAX_EXPORT_BYTES:
        raise ConfigurationError("Artifact 超出导出预算", label=label, size_bytes=ref.size_bytes)
    return ExportEntry(_archive_path(target), store.read_bytes(ref))


def _package_kind(report: WorkflowReportV2) -> tuple[PackageKind, str]:
    if report.status != "PASSED":
        return "diagnostic", f"工作流状态为 {report.status}"
    if report.simulation_status != "PASSED":
        return "diagnostic", f"仿真状态为 {report.simulation_status}，不能当作已验证"
    return "verified", "公开与隐藏仿真均 PASSED，且报告自校验通过"


def _stage_view(stage: StageResultV2) -> dict[str, object]:
    return {
        "stage": stage.stage,
        "status": stage.status,
        "attempt": stage.attempt,
        "reason_code": stage.reason_code,
        "rtl_checksum": stage.rtl_checksum,
    }


def _diagnostic(report: WorkflowReportV2, reason: str) -> dict[str, object]:
    failed = [
        _stage_view(stage)
        for stage in report.final_stages().values()
        if stage.status != "PASSED"
    ]
    return {
        "schema_version": 2,
        "run_id": report.run_id,
        "design": report.design,
        "status": report.status,
        "simulation_status": report.simulation_status,
        "verified": False,
        "reason": reason,
        "non_passed_stages": failed,
        "notes": [
            "这是诊断包：其中的 RTL 与测试资产仅用于复现失败，不代表已通过验证",
            "不要把本包当作交付物或签核证据",
        ],
    }


def _readme(
    *, report: WorkflowReportV2, package: PackageKind, reason: str, manifest: dict[str, object]
) -> str:
    verified_line = (
        "本包状态：verified——工作流与仿真均 PASSED，证据来自真实 results.xml 计数。"
        if package == "verified"
        else f"本包状态：diagnostic——{reason}；不得当作已验证工程。"
    )
    return "\n".join(
        [
            f"ChipDesign Agent v2 导出包：{report.design}",
            f"run_id: {report.run_id}",
            f"工作流状态: {report.status}；仿真状态: {report.simulation_status}",
            verified_line,
            "",
            "包含内容：",
            "  rtl/            本次运行实际使用的 RTL 版本（按 checksum 校验后导出）",
            "  spec/           已校验的结构化规格",
            "  verification/   公开测试台与登记的运行支撑模块",
            "  reference/      独立实现的参考模型（不来自 RTL）",
            "  formal/         登记的 SVA 与 SBY 配置",
            "  recipe/         示例 Makefile 与仿真配方",
            "  reports/        请求、依赖清单与工作流报告",
            "  manifest.json   成员清单与逐文件 sha256",
            "  SHA256SUMS      标准 sha256sum 清单",
            "",
            "刻意不包含：",
            "  * 隐藏测试（任何 verification_hidden / *_hidden_test.py 资产）；",
            "  * 凭据、.env、模型端点与 Docker 配置；",
            "  * 失败样本或变异体（mutants）。",
            "",
            "重要限制（不掩饰）：",
            "  1. 本包是审计快照，不是可以脱离仓库直接 make 的独立工程；示例测试台通过",
            "     Path(__file__).resolve().parents[3] 从仓库根导入 app.models.reference。",
            "  2. 复现方式：在仓库内用 workflow_v2 run --rtl <rtl 文件> 重跑，或使用",
            "     回归入口；直接把解压目录当仓库根会因为导入路径不存在而失败。",
            "  3. signoff=false：本包不构成签核、面积/时序或形式证明结论。",
            "",
            "profile_digest: " + str(manifest.get("profile_digest", "")),
            "",
        ]
    )


def _collect(
    *, store: ArtifactStore, root: Path, profile: DesignProfile, report: WorkflowReportV2,
    report_ref: ArtifactRef | None,
) -> list[ExportEntry]:
    entries: list[ExportEntry] = []

    if report.rtl is not None:
        is_sv = report.rtl.filename.endswith(".sv")
        name = report.rtl.filename if is_sv else f"{profile.design}.sv"
        entries.append(_artifact_entry(store, report.rtl, f"rtl/{name}", label="rtl"))
    if report.specification is not None:
        entries.append(
            _artifact_entry(store, report.specification, "spec/spec.json", label="spec")
        )
    entries.append(
        _artifact_entry(store, report.request, "reports/workflow_request.json", label="request")
    )
    if report.dependency_manifest is not None:
        entries.append(
            _artifact_entry(
                store, report.dependency_manifest, "reports/dependency_manifest.json",
                label="dependency_manifest",
            )
        )
    if report_ref is not None:
        entries.append(
            _artifact_entry(store, report_ref, "reports/workflow_report.json", label="report")
        )
    else:
        entries.append(
            ExportEntry(
                "reports/workflow_report.json",
                report.model_dump_json(indent=2).encode("utf-8"),
            )
        )

    entries.append(
        _repository_entry(root, profile, profile.visible.path,
                          f"verification/{PurePosixPath(profile.visible.path).name}")
    )
    for support in profile.verification_support:
        entries.append(
            _repository_entry(
                root, profile, support, f"verification/{PurePosixPath(support).name}"
            )
        )
    entries.append(
        _repository_entry(
            root, profile, profile.reference_model,
            f"reference/{PurePosixPath(profile.reference_model).name}",
        )
    )
    entries.append(
        _repository_entry(
            root, profile, profile.assertions,
            f"formal/{PurePosixPath(profile.assertions).name}",
        )
    )
    for task in profile.formal_tasks:
        entries.append(
            _repository_entry(
                root, profile, task.path, f"formal/{PurePosixPath(task.path).name}"
            )
        )
    entries.append(
        _repository_entry(
            root, profile, profile.example_makefile,
            f"recipe/{PurePosixPath(profile.example_makefile).name}",
        )
    )
    entries.append(
        _repository_entry(
            root, profile, profile.simulation_recipe,
            f"recipe/{PurePosixPath(profile.simulation_recipe).name}",
        )
    )
    return entries


def _manifest(
    *, profile: DesignProfile, report: WorkflowReportV2, package: PackageKind, reason: str,
    files: list[ExportEntry], report_ref: ArtifactRef | None,
) -> dict[str, object]:
    return {
        "schema_version": 2,
        "run_id": report.run_id,
        "design": report.design,
        "package": package,
        "reason": reason,
        "verified": package == "verified",
        "signoff": False,
        "hidden_tests_included": False,
        "profile_digest": profile.digest(),
        "status": report.status,
        "simulation_status": report.simulation_status,
        "report_artifact": None
        if report_ref is None
        else {
            "name": report_ref.name,
            "version": report_ref.version,
            "checksum": report_ref.checksum,
            "uri": report_ref.uri,
        },
        "rtl_artifact": None
        if report.rtl is None
        else {
            "name": report.rtl.name,
            "version": report.rtl.version,
            "checksum": report.rtl.checksum,
        },
        "files": [
            {
                "path": entry.archive_path,
                "sha256": content_digest(entry.data),
                "size_bytes": len(entry.data),
            }
            for entry in files
        ],
        "notes": [
            "导出包是审计快照，不是可脱离仓库独立运行的工程",
            "signoff=False：不构成签核或后端结论",
        ],
    }


def _sha256sums(files: list[ExportEntry]) -> str:
    lines = [
        f"{hashlib.sha256(entry.data).hexdigest()}  {entry.archive_path}" for entry in files
    ]
    return "\n".join(lines) + "\n"


def _write_zip(target: Path, files: list[ExportEntry]) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        bundle = zipfile.ZipFile(target, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=9)
    except FileExistsError as exc:
        raise ConfigurationError(
            "导出归档已存在，拒绝覆盖历史版本", path=str(target)
        ) from exc
    with bundle:
        for entry in files:
            info = zipfile.ZipInfo(entry.archive_path, date_time=ZIP_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            bundle.writestr(info, entry.data)


def export_project(
    *,
    store: ArtifactStore,
    root: Path,
    run_id: str,
    report: WorkflowReportV2,
    report_ref: ArtifactRef | None = None,
    export_dir: Path | None = None,
) -> ExportResult:
    """生成导出归档并落成 REPORT Artifact；失败运行只产出 diagnostic 包。"""
    if report.run_id != run_id:
        raise ConfigurationError(
            "导出 run 与报告不一致，拒绝把别处的结论挂到本次运行下",
            report_run=report.run_id,
            run_id=run_id,
        )
    root_path = Path(root).resolve()
    profile = get_design_profile(report.design, root=root_path)
    if report_ref is not None and (
        report_ref.kind is not ArtifactKind.REPORT or report_ref.run_id != run_id
    ):
        raise ConfigurationError("报告引用必须是本次运行的 REPORT Artifact", uri=report_ref.uri)

    package, reason = _package_kind(report)
    entries = _collect(
        store=store, root=root_path, profile=profile, report=report, report_ref=report_ref
    )
    if package == "diagnostic":
        payload = json.dumps(_diagnostic(report, reason), ensure_ascii=False, indent=2)
        entries.append(ExportEntry("diagnostic/DIAGNOSTIC.json", payload.encode("utf-8")))

    ordered = sorted(entries, key=lambda entry: entry.archive_path)
    paths = [entry.archive_path for entry in ordered]
    if len(paths) != len(set(paths)):
        raise ConfigurationError("导出成员路径重复，拒绝生成有歧义的归档")

    manifest = _manifest(
        profile=profile, report=report, package=package, reason=reason,
        files=ordered, report_ref=report_ref,
    )
    ordered.append(
        ExportEntry(
            "manifest.json",
            json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8"),
        )
    )
    ordered.append(ExportEntry("README.txt", _readme(
        report=report, package=package, reason=reason, manifest=manifest
    ).encode("utf-8")))
    ordered.append(ExportEntry("SHA256SUMS", _sha256sums(ordered).encode("utf-8")))
    final = sorted(ordered, key=lambda entry: entry.archive_path)

    directory = (
        Path(export_dir).expanduser().resolve()
        if export_dir is not None
        else scratch_root() / "v2-exports" / run_id
    )
    archive = directory / f"{report.design}_{package}.zip"
    _write_zip(archive, final)
    ref = store.put_file(
        run_id=run_id,
        name=f"{report.design}_v2_export",
        source=archive,
        kind=ArtifactKind.REPORT,
        media_type="application/zip",
        filename=archive.name,
    )
    return ExportResult(
        ref=ref, archive=archive, package=package, files=tuple(e.archive_path for e in final)
    )


def report_errors(report: WorkflowReportV2) -> tuple[dict[str, object], ...]:
    """从报告派生未通过阶段清单；State 没有 errors 字段，不从别处编造。"""
    items: list[dict[str, object]] = [
        {
            "code": stage.reason_code or f"{stage.stage.upper()}_NOT_PASSED",
            "message": f"{stage.stage} 阶段未通过：{stage.status}",
            "stage": stage.stage,
            "attempt": stage.attempt,
            "status": stage.status,
        }
        for stage in report.final_stages().values()
        if stage.status != "PASSED"
    ]
    if not items and report.status != "PASSED":
        items.append(
            {
                "code": report.status,
                "message": f"工作流终态为 {report.status}",
                "stage": None,
                "attempt": None,
                "status": report.status,
            }
        )
    return tuple(items)


__all__ = [
    "EXPORT_DIR_ENV",
    "ExportEntry",
    "ExportResult",
    "export_project",
    "report_errors",
]
