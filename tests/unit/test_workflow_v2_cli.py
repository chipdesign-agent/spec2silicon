"""v2 CLI：参数契约、报告/导出编排与退出码。**不启动工作流本身**。

``run`` / ``ladder`` 会真实执行仿真，因此这里只验证它们的参数解析与前置守卫；
报告与导出子命令是纯读写，可以直接跑。
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.errors import ArtifactNotFoundError, ConfigurationError
from app.models.enums import ArtifactKind
from app.runtime.workspace import repository_root
from app.storage.artifact_store import ArtifactStore
from app.workflow.v2 import cli
from app.workflow.v2.contracts import read_repository_file
from app.workflow.v2.registry import get_design_profile
from app.workflow.v2.schemas import WorkflowOptionsV2, WorkflowReportV2

ROOT = repository_root()
RUN = "v2-cli-0001"
REQUIREMENT = "设计一个 8 位同步 FIFO，深度 16"


def _store(tmp_path: Path) -> ArtifactStore:
    return ArtifactStore(tmp_path / "artifacts")


def _blocked_report(store: ArtifactStore) -> WorkflowReportV2:
    request = store.put_json(
        run_id=RUN,
        name="workflow_request",
        payload={"design": "fifo", "schema_version": 2},
        filename="workflow_request.json",
    )
    return WorkflowReportV2(
        run_id=RUN,
        design="fifo",
        status="BLOCKED",
        options=WorkflowOptionsV2(),
        request=request,
    )


def _archive(store: ArtifactStore, report: WorkflowReportV2):
    return store.put_json(
        run_id=RUN,
        name="fifo_v2_report",
        payload=report.model_dump(mode="json"),
        kind=ArtifactKind.REPORT,
        filename="workflow_report.json",
    )


def _run_args(*extra: str):
    parser = cli.build_parser()
    return parser.parse_args(
        ["run", "--design", "fifo", "--requirement", REQUIREMENT, *extra]
    )


# --------------------------------------------------------------------------- 参数


def test_run_parser_defaults_are_untrusted() -> None:
    args = _run_args()

    assert args.trusted is False
    assert args.generate is False and args.rtl is None
    assert args.seed == 20261112
    assert args.max_debug_attempts == 2

    options = cli._options(args)
    assert options.trace_format == "none"
    assert options.required_stages() == ("spec", "design", "lint", "visible", "hidden")


def test_run_parser_maps_optional_stages() -> None:
    args = _run_args("--waves", "--coverage", "--assertions", "--formal", "fifo_bmc")

    options = cli._options(args)
    assert options.trace_format == "vcd"
    assert options.assertions is True
    assert options.coverage is True
    assert options.formal_tasks == ("fifo_bmc",)
    assert options.required_stages() == (
        "spec", "design", "lint", "visible", "hidden", "coverage", "formal",
    )


def test_parser_rejects_conflicting_rtl_sources(tmp_path: Path) -> None:
    parser = cli.build_parser()
    with pytest.raises(SystemExit):
        parser.parse_args(
            [
                "run", "--design", "fifo", "--requirement", REQUIREMENT,
                "--rtl", str(tmp_path / "fifo.sv"), "--generate",
            ]
        )


def test_exit_code_mapping() -> None:
    assert cli._exit_code("PASSED") == cli.EXIT_PASSED
    assert cli._exit_code("FAILED") == cli.EXIT_FAILED
    for status in ("BLOCKED", "INTERRUPTED", "ERROR", "RUNNING"):
        assert cli._exit_code(status) == cli.EXIT_BLOCKED


# --------------------------------------------------------------------------- RTL 输入


def test_rtl_input_defaults_to_registered_golden(tmp_path: Path) -> None:
    store = _store(tmp_path)
    profile = get_design_profile("fifo", root=ROOT)

    rtl = cli._rtl_input(
        store, root=ROOT, profile=profile, run_id=RUN, args=_run_args()
    )

    assert rtl.kind == "artifact"
    assert rtl.artifact.kind is ArtifactKind.RTL
    assert rtl.artifact.filename == "fifo.sv"
    expected = read_repository_file(ROOT, profile.golden_rtl, limit=cli.MAX_RTL_BYTES)
    assert store.read_bytes(rtl.artifact) == expected


def test_rtl_input_generate_touches_no_artifacts(tmp_path: Path) -> None:
    store = _store(tmp_path)
    profile = get_design_profile("fifo", root=ROOT)

    rtl = cli._rtl_input(
        store, root=ROOT, profile=profile, run_id=RUN, args=_run_args("--generate")
    )

    assert rtl.kind == "generate"
    assert store.manifest(RUN) == []


def test_rtl_input_rejects_missing_file(tmp_path: Path) -> None:
    store = _store(tmp_path)
    profile = get_design_profile("fifo", root=ROOT)

    with pytest.raises(ConfigurationError):
        cli._rtl_input(
            store,
            root=ROOT,
            profile=profile,
            run_id=RUN,
            args=_run_args("--rtl", str(tmp_path / "nope.sv")),
        )


# --------------------------------------------------------------------------- 报告


def test_report_command_prints_archived_report(tmp_path: Path, capsys) -> None:
    store = _store(tmp_path)
    ref = _archive(store, _blocked_report(store))

    code = cli.main(["report", "--run-id", RUN, "--store", str(tmp_path / "artifacts")])

    assert code == cli.EXIT_PASSED
    payload = json.loads(capsys.readouterr().out)
    assert payload["artifact"] == ref.uri
    assert payload["checksum"] == ref.checksum
    assert payload["report"]["status"] == "BLOCKED"


def test_report_command_without_report_exits_blocked(tmp_path: Path, capsys) -> None:
    store = _store(tmp_path)
    store.put_text(
        run_id=RUN, name="log", text="no report\n", kind=ArtifactKind.LOG, filename="log.txt"
    )

    code = cli.main(["report", "--run-id", RUN, "--store", str(tmp_path / "artifacts")])

    assert code == cli.EXIT_BLOCKED
    error = json.loads(capsys.readouterr().err)
    assert error["code"] == "ARTIFACT_NOT_FOUND"


def test_report_ref_honours_explicit_name_and_version(tmp_path: Path) -> None:
    store = _store(tmp_path)
    report = _blocked_report(store)
    first = _archive(store, report)
    second = _archive(store, report)
    assert (first.version, second.version) == (1, 2)

    latest = cli._report_ref(store, RUN)
    assert latest.version == 2
    pinned = cli._report_ref(store, RUN, name="fifo_v2_report", version=1)
    assert pinned.version == 1

    with pytest.raises(ArtifactNotFoundError):
        cli._report_ref(store, RUN, name="fifo_v2_report", version=9)
    with pytest.raises(ArtifactNotFoundError):
        cli._report_ref(store, RUN, name="fifo_v2_report_missing")


# --------------------------------------------------------------------------- 导出与守卫


def test_export_command_returns_diagnostic_package(tmp_path: Path, capsys) -> None:
    store = _store(tmp_path)
    _archive(store, _blocked_report(store))

    code = cli.main(
        [
            "export", "--run-id", RUN,
            "--store", str(tmp_path / "artifacts"),
            "--export-dir", str(tmp_path / "exports"),
            "--json",
        ]
    )

    assert code == cli.EXIT_BLOCKED
    payload = json.loads(capsys.readouterr().out)
    assert payload["package"] == "diagnostic"
    assert Path(payload["archive"]).is_file()
    assert payload["artifact"]["name"] == "fifo_v2_export"
    assert "diagnostic/DIAGNOSTIC.json" in payload["files"]


def test_ladder_rejects_unregistered_design(capsys) -> None:
    code = cli.main(["ladder", "--designs", "fifo,nope"])

    assert code == cli.EXIT_BLOCKED
    error = json.loads(capsys.readouterr().err)
    assert error["code"] == "CONFIGURATION_ERROR"
    assert error["context"]["designs"] == ["nope"]
