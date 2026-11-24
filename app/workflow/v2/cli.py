"""v2 命令行入口：run / ladder / report / export / serve。

业务逻辑一律委托正式模块（``graph`` / ``regression`` / ``export`` / ``sandbox`` 与
``app.api.v2``），本文件只做参数解析、环境装载与输出编排。默认按"不可信输入"
处理（必须 Docker 隔离）；``--trusted`` 是运维对本地输入的显式担保，输出里仍会
如实给出 ``effective=none`` 的原因，不假装已隔离。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

from pydantic import ValidationError

from app.errors import (
    ArtifactNotFoundError,
    ChipDesignError,
    ConfigurationError,
)
from app.models.artifacts import ArtifactRef
from app.models.coverage import CoveragePolicy, CoverageThresholds
from app.models.enums import ArtifactKind
from app.models.rtl_bundle import BundleTextInput, SourceText
from app.models.specification import DesignSpec
from app.runtime.env import env_file_path, load_env_file
from app.storage.artifact_store import ArtifactStore
from app.storage.factory import StorageSettings
from app.tools.eda.rtl_bundle import store_bundle, store_registered_bundle
from app.verification.mutation_v2.models import MutationPolicy
from app.workflow.v2.contracts import read_repository_file
from app.workflow.v2.export import export_project, report_errors
from app.workflow.v2.graph import new_run_id, run_workflow_v2
from app.workflow.v2.registry import DesignProfile, get_design_profile, supported_designs
from app.workflow.v2.regression import (
    RegressionBaselineV2,
    RegressionPlanV2,
    WorkflowCaseRunner,
    archive_report,
    golden_case,
    new_regression_run_id,
    run_regression_v2,
)
from app.workflow.v2.sandbox import prepare_executor
from app.workflow.v2.schemas import (
    ArtifactRTLInput,
    BundleRTLInput,
    GeneratedRTLInput,
    WorkflowOptionsV2,
    WorkflowReportV2,
    WorkflowRequestV2,
)

REPO_ROOT = Path(__file__).resolve().parents[3]

EXIT_PASSED = 0
EXIT_FAILED = 1
EXIT_BLOCKED = 2

MAX_RTL_BYTES = 1024 * 1024


def _load_project_env() -> None:
    """加载仓库根 ``.env``（不覆盖已有变量、不打印值）；测试可显式禁用。"""
    path = env_file_path(REPO_ROOT / ".env")
    if path is not None:
        load_env_file(path)


def _store(args: argparse.Namespace) -> ArtifactStore:
    """CLI 与 API 共用同一套存储装配（``CDA_STORAGE_BACKEND`` 决定是否进 MinIO/MySQL）。"""
    root = Path(args.store).expanduser().resolve() if args.store else REPO_ROOT / "artifacts"
    return StorageSettings.from_env().build_store(root)


def _emit(payload: Mapping[str, object], *, as_json: bool) -> None:
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
        return
    for key, value in payload.items():
        print(f"{key}: {json.dumps(value, ensure_ascii=False, default=str)}")


def _exit_code(status: str) -> int:
    if status == "PASSED":
        return EXIT_PASSED
    if status == "FAILED":
        return EXIT_FAILED
    return EXIT_BLOCKED


def _isolated_rtl(
    store: ArtifactStore,
    *,
    root: Path,
    profile: DesignProfile,
    run_id: str,
    source: Path,
) -> ArtifactRef:
    data = source.read_bytes()
    if not 0 < len(data) <= MAX_RTL_BYTES:
        raise ConfigurationError("RTL 文件为空或超过 1 MiB", path=str(source))
    return store.put_bytes(
        run_id=run_id,
        name=f"{profile.design}_v2_input_rtl",
        data=data,
        kind=ArtifactKind.RTL,
        media_type="text/x-systemverilog",
        filename=f"{profile.design}.sv",
    )


def _rtl_input(
    store: ArtifactStore,
    *,
    root: Path,
    profile: DesignProfile,
    run_id: str,
    args: argparse.Namespace,
):
    if args.generate:
        return GeneratedRTLInput()
    if getattr(args, "bundle", None) is not None:
        path = Path(args.bundle).expanduser()
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 64 * 1024 * 1024:
            raise ConfigurationError("bundle JSON缺失、为符号链接或超限")
        source = BundleTextInput.model_validate_json(path.read_bytes())
        if source.top != profile.top or source.parameters != profile.parameter_values:
            raise ConfigurationError("bundle与登记包/参数不匹配")
        return BundleRTLInput(bundle=store_bundle(store, run_id, source))
    if args.rtl is not None:
        source = Path(args.rtl).expanduser()
        if not source.is_file():
            raise ConfigurationError("RTL 文件不存在", path=str(source))
        if profile.verification_package != "legacy":
            text = source.read_bytes()
            if not 0 < len(text) <= MAX_RTL_BYTES:
                raise ConfigurationError("RTL为空或超限")
            return BundleRTLInput(bundle=store_bundle(store, run_id, BundleTextInput(
                top=profile.top, entry_file=f"{profile.design}.sv", parameters=profile.parameter_values,
                files=(SourceText(path=f"{profile.design}.sv", text=text.decode("utf-8")),))))
        return ArtifactRTLInput(
            artifact=_isolated_rtl(
                store, root=root, profile=profile, run_id=run_id, source=source
            )
        )
    if profile.verification_package != "legacy":
        return BundleRTLInput(bundle=store_registered_bundle(store, run_id, root=root,
            top=profile.top, entry=profile.golden_rtl, sources=profile.golden_sources,
            parameters=profile.parameter_values))
    data = read_repository_file(root, profile.golden_rtl, limit=MAX_RTL_BYTES)
    ref = store.put_bytes(
        run_id=run_id,
        name=f"{profile.design}_v2_input_rtl",
        data=data,
        kind=ArtifactKind.RTL,
        media_type="text/x-systemverilog",
        filename=f"{profile.design}.sv",
    )
    return ArtifactRTLInput(artifact=ref)


def _options(args: argparse.Namespace) -> WorkflowOptionsV2:
    line = getattr(args, "line_min", None)
    toggle = getattr(args, "toggle_min", None)
    thresholds = None if line is None and toggle is None else CoverageThresholds(line_min=line, toggle_min=toggle)
    return WorkflowOptionsV2(
        seed=args.seed,
        timeout_s=args.timeout,
        max_debug_attempts=args.max_debug_attempts,
        trace_format="vcd" if args.waves else "none",
        assertions=args.assertions,
        coverage=args.coverage,
        coverage_policy=CoveragePolicy(mode="required" if getattr(args, "coverage_required", False) else "report-only",
            thresholds=thresholds, functional_required=getattr(args, "functional_required", False)),
        mutation=getattr(args, "mutation", False),
        mutation_policy=MutationPolicy(mode="required" if getattr(args, "mutation_required", False) else "report-only",
            minimum_score=getattr(args, "mutation_minimum", None)),
        formal_tasks=tuple(args.formal or ()),
        synth=args.synth,
        schematic=args.schematic,
        backend=args.backend,
        pdk_id=args.pdk_id,
    )


def _report_ref(
    store: ArtifactStore, run_id: str, *, name: str | None = None, version: int | None = None
) -> ArtifactRef:
    if name is not None:
        refs = store.versions(run_id, name)
        if not refs:
            raise ArtifactNotFoundError("Artifact 不存在", run_id=run_id, name=name)
        if version is None:
            return refs[-1]
        for ref in refs:
            if ref.version == version:
                return ref
        raise ArtifactNotFoundError(
            "Artifact 版本不存在", run_id=run_id, name=name, version=version
        )
    refs = [
        ref
        for ref in store.manifest(run_id)
        if ref.kind is ArtifactKind.REPORT and ref.name.endswith("_v2_report")
    ]
    if not refs:
        raise ArtifactNotFoundError("该运行没有 v2 工作流报告", run_id=run_id)
    return refs[-1]


def _load_report(store: ArtifactStore, ref: ArtifactRef) -> WorkflowReportV2:
    if ref.kind is not ArtifactKind.REPORT:
        raise ConfigurationError("工作流报告必须是 REPORT Artifact", uri=ref.uri)
    try:
        return WorkflowReportV2.model_validate_json(store.read_bytes(ref))
    except ValidationError as exc:
        raise ConfigurationError("归档内容不是结构化 v2 报告", uri=ref.uri) from exc


# --------------------------------------------------------------------------- run


def _cmd_run(args: argparse.Namespace) -> int:
    root = REPO_ROOT
    env = dict(os.environ)
    package = getattr(args, "verification_package", "legacy")
    parameters = None if getattr(args, "parameters", None) is None else json.loads(args.parameters)
    profile = get_design_profile(args.design, root=root, verification_package=package, parameters=parameters)
    options = _options(args)
    store = _store(args)
    run_id = new_run_id()
    rtl = _rtl_input(store, root=root, profile=profile, run_id=run_id, args=args)
    spec_ref = None
    if getattr(args, "spec_json", None) is not None:
        path = Path(args.spec_json).expanduser()
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 256 * 1024:
            raise ConfigurationError("结构化规格JSON缺失或超限")
        specification = DesignSpec.model_validate_json(path.read_bytes())
        spec_ref = store.put_json(run_id=run_id, name=f"{args.design}_input_specification",
            payload=specification.model_dump(mode="json"), kind=ArtifactKind.SPEC, filename="spec.json")
    request = WorkflowRequestV2(
        design=args.design, verification_package=package, parameters=profile.parameter_values,
        requirement=args.requirement,
        rtl=rtl,
        spec_source="artifact" if spec_ref is not None else "llm" if args.spec_llm else "registered",
        spec_artifact=spec_ref,
        llm_mode=args.llm_mode,
        options=options,
    )
    executor, plan = prepare_executor(
        root=root,
        example_dir=root / "examples" / args.design,
        env=env,
        trusted=args.trusted,
    )
    result = run_workflow_v2(
        request,
        run_id=run_id,
        env=env,
        root=root,
        store=store,
        executor=executor,
        record_dir=args.record_dir,
    )
    payload = {
        "run_id": result.run_id,
        "status": result.status,
        "simulation_status": result.report.simulation_status,
        "verification_package": result.report.verification_package,
        "parameters": result.report.parameters,
        "bundle_digest": None if result.report.rtl_bundle is None else result.report.rtl_bundle.digest,
        "isolation": plan.describe(),
        "errors": list(report_errors(result.report)),
        "report": {
            "name": result.report_ref.name,
            "version": result.report_ref.version,
            "checksum": result.report_ref.checksum,
            "uri": result.report_ref.uri,
        },
    }
    _emit(payload, as_json=args.json)
    return _exit_code(result.status)


# --------------------------------------------------------------------------- ladder


def _split(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


def _cmd_ladder(args: argparse.Namespace) -> int:
    root = REPO_ROOT
    env = dict(os.environ)
    designs = _split(args.designs) or ["fifo"]
    unknown = [design for design in designs if design not in supported_designs()]
    if unknown:
        raise ConfigurationError("未登记设计", designs=unknown)
    store = _store(args)
    run_id = new_regression_run_id()
    package = getattr(args, "verification_package", "legacy")
    configurations = (
        {} if getattr(args, "parameters_by_design", None) is None
        else json.loads(args.parameters_by_design)
    )
    if not isinstance(configurations, dict) or not set(configurations) <= set(designs):
        raise ConfigurationError("回归参数必须按所选design登记")
    cases = tuple(
        golden_case(store, run_id=run_id, design=design, root=root,
                    verification_package=package, parameters=configurations.get(design)) for design in designs
    )
    plan = RegressionPlanV2(
        schema_version=3 if package != "legacy" else 2, cases=cases,
        suites=tuple(_split(args.suites) or ["visible"]),
        seeds=tuple(int(seed) for seed in _split(args.seeds) or ["20261112"]),
        repetitions=args.repetitions,
        require_full_ladder=not args.partial,
    )
    baseline: RegressionBaselineV2 | None = None
    if args.baseline is not None:
        baseline = RegressionBaselineV2.model_validate_json(
            Path(args.baseline).expanduser().read_bytes()
        )
    runner = WorkflowCaseRunner(store, root=root, env=env, record_dir=args.record_dir)
    report = run_regression_v2(plan, runner, run_id=run_id, baseline=baseline, root=root)
    ref = archive_report(store, run_id=run_id, report=report)
    payload = {
        "run_id": report.run_id,
        "status": report.status,
        "ladder_complete": report.ladder_complete,
        "groups": len(report.groups),
        "report": {"name": ref.name, "version": ref.version, "checksum": ref.checksum},
        "notes": list(report.notes)
        + [
            "ladder 只回归仓库登记 golden（可信资产），不装配 Docker；候选 RTL 请走 run",
            "若需要不可信候选的隔离回归，应通过 v2 API 提交而不是本子命令",
        ],
    }
    _emit(payload, as_json=args.json)
    return _exit_code(report.status)


# --------------------------------------------------------------------------- report


def _cmd_report(args: argparse.Namespace) -> int:
    store = _store(args)
    ref = _report_ref(store, args.run_id, name=args.name, version=args.version)
    report = _load_report(store, ref)
    _emit(
        {"artifact": ref.uri, "checksum": ref.checksum, "report": report.model_dump(mode="json")},
        as_json=True,
    )
    return EXIT_PASSED


# --------------------------------------------------------------------------- export


def _cmd_export(args: argparse.Namespace) -> int:
    store = _store(args)
    ref = _report_ref(store, args.run_id)
    report = _load_report(store, ref)
    export_dir = Path(args.export_dir).expanduser() if args.export_dir else None
    result = export_project(
        store=store,
        root=REPO_ROOT,
        run_id=args.run_id,
        report=report,
        report_ref=ref,
        export_dir=export_dir,
    )
    payload = {
        "run_id": args.run_id,
        "package": result.package,
        "archive": str(result.archive),
        "artifact": {
            "name": result.ref.name,
            "version": result.ref.version,
            "checksum": result.ref.checksum,
            "size_bytes": result.ref.size_bytes,
        },
        "files": list(result.files),
    }
    _emit(payload, as_json=args.json)
    return _exit_code(report.status)


# --------------------------------------------------------------------------- serve


def _cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn  # 延迟导入：run/report 等子命令不依赖服务器栈

    from app.api.v2.app import ApiV2Settings, create_v2_app

    settings = ApiV2Settings.from_env()
    uvicorn.run(
        create_v2_app(settings=settings),
        host=args.host,
        port=args.port,
        log_level=args.log_level,
    )
    return EXIT_PASSED


# --------------------------------------------------------------------------- 解析


def _add_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--store", help="Artifact 根目录（默认 <repo>/artifacts）")
    parser.add_argument("--json", action="store_true", help="以 JSON 输出结果")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="workflow_v2",
        description="ChipDesign Agent v2 工作流入口（run/ladder/report/export/serve）",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="按受控 RTL 输入运行一次 v2 工作流")
    _add_common(run)
    run.add_argument("--design", required=True, choices=supported_designs())
    run.add_argument("--requirement", required=True)
    source = run.add_mutually_exclusive_group()
    source.add_argument("--rtl", help="本地 RTL 文件（内容将存成 <design>.sv Artifact）")
    source.add_argument("--generate", action="store_true", help="由模型生成 RTL（需 LLM 配置）")
    source.add_argument("--bundle", help="完整BundleTextInput JSON，仅路径/角色/文本清单，不接受宿主文件引用")
    run.add_argument("--verification-package", choices=["legacy", "enhanced-v1"], default="legacy")
    run.add_argument("--parameters", help="登记参数JSON对象；与验证包严格匹配")
    specification = run.add_mutually_exclusive_group()
    specification.add_argument("--spec-llm", action="store_true", help="由模型生成规格（默认用注册规格）")
    specification.add_argument("--spec-json", help="结构化DesignSpec JSON；行为仍限登记范围")
    run.add_argument("--llm-mode", choices=["live", "record", "replay"])
    run.add_argument("--record-dir")
    run.add_argument("--seed", type=int, default=20261112)
    run.add_argument("--timeout", type=float, default=1800.0)
    run.add_argument("--max-debug-attempts", type=int, default=2)
    run.add_argument("--waves", action="store_true", help="采集 vcd 波形")
    run.add_argument("--assertions", action="store_true")
    run.add_argument("--coverage", action="store_true")
    run.add_argument("--coverage-required", action="store_true")
    run.add_argument("--line-min", type=float)
    run.add_argument("--toggle-min", type=float)
    run.add_argument("--functional-required", action="store_true")
    run.add_argument("--mutation", action="store_true")
    run.add_argument("--mutation-required", action="store_true")
    run.add_argument("--mutation-minimum", type=float)
    run.add_argument("--formal", action="append", metavar="TASK", help="形式任务名（可重复）")
    run.add_argument("--synth", action="store_true")
    run.add_argument("--schematic", action="store_true")
    run.add_argument("--backend", action="store_true")
    run.add_argument("--pdk-id")
    run.add_argument(
        "--trusted", action="store_true",
        help="声明本地输入可信（仍需 EDA_ALLOW_UNSAFE_NONE 才可无隔离）",
    )
    run.set_defaults(handler=_cmd_run)

    ladder = sub.add_parser("ladder", help="按注册 golden 跑指纹回归与设计阶梯")
    _add_common(ladder)
    ladder.add_argument("--designs", default="fifo", help="逗号分隔的设计 ID")
    ladder.add_argument("--verification-package", choices=["legacy", "enhanced-v1"], default="legacy")
    ladder.add_argument("--parameters-by-design", help="按design键给出登记参数的JSON对象")
    ladder.add_argument("--suites", default="visible", help="visible / hidden / 两者逗号分隔")
    ladder.add_argument("--seeds", default="20261112", help="逗号分隔的 seed")
    ladder.add_argument("--repetitions", type=int, default=1)
    ladder.add_argument("--partial", action="store_true", help="允许不完整阶梯（不要求 L0..L4）")
    ladder.add_argument("--baseline", help="基线 JSON 文件（显式指定，不猜最新）")
    ladder.add_argument("--record-dir")
    ladder.set_defaults(handler=_cmd_ladder)

    report = sub.add_parser("report", help="打印已归档的 v2 工作流报告")
    _add_common(report)
    report.add_argument("--run-id", required=True)
    report.add_argument("--name", help="候选名含多个报告时显式指定")
    report.add_argument("--version", type=int)
    report.set_defaults(handler=_cmd_report)

    export = sub.add_parser("export", help="导出审计快照（verified / diagnostic）")
    _add_common(export)
    export.add_argument("--run-id", required=True)
    export.add_argument("--export-dir", help="归档输出目录（默认 scratch/v2-exports/<run_id>）")
    export.set_defaults(handler=_cmd_export)

    serve = sub.add_parser("serve", help="启动独立 v2 API")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--log-level", default="info")
    serve.set_defaults(handler=_cmd_serve)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    _load_project_env()
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        return int(args.handler(args))
    except ChipDesignError as exc:
        print(json.dumps(exc.to_dict(), ensure_ascii=False), file=sys.stderr)
        return EXIT_BLOCKED
    except ValidationError as exc:
        payload = {
            "code": "INVALID_REQUEST",
            "message": "参数未通过结构化校验",
            "context": {"errors": exc.errors(include_url=False)},
        }
        print(json.dumps(payload, ensure_ascii=False, default=str), file=sys.stderr)
        return EXIT_BLOCKED
    except OSError as exc:
        print(
            json.dumps(
                {"code": "IO_ERROR", "message": f"{type(exc).__name__}: {exc}"},
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
        return EXIT_BLOCKED


if __name__ == "__main__":  # pragma: no cover - 由 shim 调用
    raise SystemExit(main())


__all__ = ["build_parser", "main"]
