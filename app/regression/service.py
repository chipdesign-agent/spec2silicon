"""串行回归编排；清单由正式设计目录生成，不发现或运行 mutants。"""
from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from pathlib import Path

from app.errors import ChipDesignError, ConfigurationError, SimulationResultError
from app.models.enums import ArtifactKind
from app.persistence.regression_store import RegressionStore
from app.runtime.process import ProcessExecutor
from app.runtime.workspace import RunWorkspace, repository_root, require_space
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.cocotb_runner import CocotbRunner

DESIGNS = ("fifo", "async_fifo", "apb", "uart", "spi", "axi_lite")


@dataclass(frozen=True)
class RegressionCase:
    design: str
    test_id: str
    seed: int
    rtl: Path
    testbench: Path
    expected_tests: int


def select_cases(designs: tuple[str, ...], test_ids: tuple[str, ...], seeds: tuple[int, ...],
                 rtl_overrides: dict[str, str] | None = None) -> list[RegressionCase]:
    if not designs or set(designs) - set(DESIGNS) or not seeds:
        raise ConfigurationError("设计或 seed 清单非法")
    if set(test_ids) - {"visible", "hidden"} or not test_ids:
        raise ConfigurationError("用例集必须为 visible/hidden")
    result = []
    for design in dict.fromkeys(designs):
        directory = repository_root() / "examples" / design
        rtl = (directory / (rtl_overrides or {}).get(design, f"rtl/{design}.sv")).resolve()
        if not rtl.is_relative_to(directory) or "mutants" in rtl.parts or rtl.suffix != ".sv":
            raise ConfigurationError("RTL 输入越界或属于禁用集合")
        for test_id in dict.fromkeys(test_ids):
            test = directory / ("verification" if test_id == "visible" else "verification_hidden")
            test /= f"{design}_{'test' if test_id == 'visible' else 'hidden_test'}.py"
            if not rtl.is_file() or not test.is_file():
                raise ConfigurationError("设计资产尚不齐全", design=design)
            count = (7 if test_id == "visible" else 3) if design == "fifo" else 1
            result.extend(RegressionCase(design, test_id, seed, rtl, test, count)
                          for seed in dict.fromkeys(seeds))
    return result


def _evidence_state(*, exists: bool, used: bool, error: str | None) -> str:
    """区分四种证据状态；两份证据各自计数，不得互相顶替。"""
    if not exists:
        return "absent"
    if used:
        return "provided"
    return "invalid" if error else "archived"


def run_regression(*, cases: list[RegressionCase], executor: ProcessExecutor,
                   store: ArtifactStore, database: RegressionStore, repeats: int = 3,
                   promote: bool = False, compare_batch: str | None = None,
                   coverage: bool = False, assertions: bool = False) -> dict:
    if repeats < 3 or not cases:
        raise ConfigurationError("回归至少重复三次且清单非空")
    require_space(jobs=len(cases) * repeats)
    batch = RunWorkspace.create("regression")
    with batch.active():
        inputs = []
        manifest = []
        for index, case in enumerate(cases):
            refs = {
                "rtl": store.put_file(run_id=batch.run_id, name=f"rtl_{index}", source=case.rtl,
                                      kind=ArtifactKind.RTL),
                "test": store.put_file(
                    run_id=batch.run_id, name=f"test_{index}", source=case.testbench,
                    kind=ArtifactKind.TESTBENCH,
                ),
            }
            if assertions:
                checker = (
                    repository_root() / "examples" / case.design / "formal"
                    / f"{case.design}_sva.sv"
                )
                if not checker.is_file():
                    raise ConfigurationError("设计缺少已登记的断言文件", design=case.design)
                refs["assertions"] = store.put_file(
                    run_id=batch.run_id, name=f"assertions_{index}",
                    source=checker, kind=ArtifactKind.FORMAL,
                )
            inputs.append(refs)
            manifest.append({"design": case.design, "test_id": case.test_id, "seed": case.seed,
                "expected_tests": case.expected_tests, "checksum_rtl": refs["rtl"].checksum,
                "checksum_test": refs["test"].checksum})
        database.begin(batch.run_id, manifest, repeats)
        for case, initial_refs in zip(cases, inputs, strict=True):
            for repetition in range(repeats):
                require_space()
                # 测试与 RTL 在批次期间不得变化；没有发生的执行不会被填成数据库行。
                for key, path in (("rtl", case.rtl), ("test", case.testbench)):
                    if store.read_bytes(initial_refs[key]) != path.read_bytes():
                        raise ConfigurationError("批次期间输入被修改，停止回归")
                checker = None
                if assertions:
                    checker = (
                        repository_root() / "examples" / case.design / "formal"
                        / f"{case.design}_sva.sv"
                    )
                    if store.read_bytes(initial_refs["assertions"]) != checker.read_bytes():
                        raise ConfigurationError("批次期间断言文件被修改，停止回归")
                invocation = "regress-" + uuid.uuid4().hex
                runner = CocotbRunner(executor, store,
                    example_dir=repository_root() / "examples" / case.design, design=case.design)
                refs = dict(initial_refs)
                try:
                    run = runner.run(run_id=invocation, rtl=str(case.rtl), seed=case.seed,
                        testbench=str(case.testbench), expected_tests=case.expected_tests,
                        coverage=coverage, assertions=checker)
                    refs["results"] = run.summary.results_xml
                    if run.failure_window is not None:
                        refs["failure_window"] = run.failure_window
                    if run.cycle_trace is not None:
                        refs["cycle_trace"] = run.cycle_trace
                    window_error = run.failure_window_error
                    trace_error = run.cycle_trace_error
                    directory = run.results_path.parent
                except ChipDesignError as exc:
                    # 只有运行器落盘的真实 execution.json 可作为一次执行的证据。
                    try:
                        directory = runner.results_path().parent
                    except SimulationResultError:
                        raise exc from None
                    if not (directory / "execution.json").is_file():
                        raise
                    refs["adapter_error"] = store.put_json(run_id=invocation,
                        name="adapter_error", payload=exc.to_dict(), kind=ArtifactKind.LOG)
                    if (directory / "results.xml").is_file():
                        refs["results"] = store.put_file(run_id=invocation, name="results",
                            source=directory / "results.xml", kind=ArtifactKind.RESULTS_XML)
                    window_error = trace_error = None
                refs["execution"] = store.put_file(run_id=invocation, name="execution",
                    source=directory / "execution.json", kind=ArtifactKind.LOG)
                if (directory / "failure_context.json").is_file() and "failure_window" not in refs:
                    refs["failure_window"] = store.put_file(
                        run_id=invocation, name="signal_window",
                        source=directory / "failure_context.json", kind=ArtifactKind.REPORT,
                    )
                if (directory / "cycle_trace.json").is_file() and "cycle_trace" not in refs:
                    refs["cycle_trace"] = store.put_file(
                        run_id=invocation, name="cycle_trace",
                        source=directory / "cycle_trace.json", kind=ArtifactKind.REPORT,
                    )
                for name, filename in (("coverage_line", "coverage.info"),
                                       ("coverage_toggle", "toggle.info"),
                                       ("coverage_summary", "summary.txt")):
                    if coverage and (directory / filename).is_file():
                        refs[name] = store.put_file(run_id=invocation, name=name,
                            source=directory / filename, kind=ArtifactKind.COVERAGE)
                has_window = (directory / "failure_context.json").is_file()
                has_trace = (directory / "cycle_trace.json").is_file()
                if case.test_id == "visible" and (has_window or has_trace):
                    from app.agent.context.debug_context import build_debug_context
                    from app.tools.eda.cycle_trace import load_cycle_trace
                    from app.tools.eda.failure_window import load_failure_window
                    # 两份证据分别判读：一份格式非法不得拖垮另一份，更不能否决真实执行。
                    window = None
                    trace = None
                    if "failure_window" in refs:
                        try:
                            window = load_failure_window(store.path_of(refs["failure_window"]))
                        except (ChipDesignError, OSError, ValueError) as exc:
                            window_error = getattr(exc, "code", "FAILURE_WINDOW_INVALID")
                    if "cycle_trace" in refs:
                        try:
                            trace = load_cycle_trace(store.path_of(refs["cycle_trace"]))
                        except (ChipDesignError, OSError, ValueError) as exc:
                            trace_error = getattr(exc, "code", "CYCLE_TRACE_INVALID")
                    if window is not None or trace is not None:
                        context = build_debug_context(design=case.design, rtl_ref=refs["rtl"],
                            store=store, visibility="visible", window=window, trace=trace)
                        refs["debug_context"] = store.put_json(run_id=invocation,
                            name="debug_context",
                            payload=context.model_dump(mode="json"), kind=ArtifactKind.REPORT)
                    # refs 只存 ArtifactRef（RegressionStore.record 会逐个 verify），
                    # 所以两份证据的状态单独落一份 REPORT，不混进引用表。
                    refs["evidence_status"] = store.put_json(run_id=invocation,
                        name="evidence_status", kind=ArtifactKind.REPORT,
                        payload={
                            "schema_version": 1,
                            "failure_window": _evidence_state(exists=has_window,
                                used=window is not None, error=window_error),
                            "cycle_trace": _evidence_state(exists=has_trace,
                                used=trace is not None, error=trace_error),
                            "failure_window_error": window_error,
                            "cycle_trace_error": trace_error,
                        })
                database.record(batch_id=batch.run_id, run_id=invocation, design=case.design,
                    test_id=case.test_id, seed=case.seed, repetition=repetition, refs=refs)
        database.finish(batch.run_id)
        previous = database.snapshot(compare_batch) if compare_batch else None
        comparison = database.compare(batch.run_id, previous)
        isolation = "docker" if executor.sandboxed else "none"
        report = {
            "batch_id": batch.run_id, "comparison": comparison,
            "baseline_updated": False, "isolation": isolation,
        }
        if promote:
            database.promote(batch.run_id)
            report["baseline_updated"] = True
        with (batch.path / "regression.json").open("x", encoding="utf-8") as stream:
            json.dump(report, stream, ensure_ascii=False, indent=2)
        store.put_json(run_id=batch.run_id, name="regression", payload=report)
        return report
