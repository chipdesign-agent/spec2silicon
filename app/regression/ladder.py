"""从已封存回归的 Artifact 生成设计阶梯表，不推断缺失数字。"""
from __future__ import annotations

import json
from typing import Any

from app.errors import ConfigurationError, SimulationResultError
from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind
from app.models.execution import ExecutionResult
from app.persistence.regression_store import RegressionStore
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.coverage import parse_coverage
from app.tools.eda.results_xml import parse_results_xml

LEVELS = {
    "fifo": "L0", "async_fifo": "L1", "apb": "L2", "uart": "L3", "spi": "L3", "axi_lite": "L4",
}


def summarize_ladder(
    database: RegressionStore, store: ArtifactStore, batch_id: str
) -> dict[str, Any]:
    snapshot = database.snapshot(batch_id)
    rows: list[dict[str, Any]] = []
    for key, case in snapshot["cases"].items():
        design, test_id, seed = json.loads(key)
        if design not in LEVELS or test_id not in {"visible", "hidden"}:
            raise ConfigurationError("阶梯批次含未登记的设计或测试集")
        expected_tests = (7 if test_id == "visible" else 3) if design == "fifo" else 1
        for repetition, run in enumerate(case["runs"]):
            refs = {
                name: ArtifactRef.model_validate(value) for name, value in run["artifacts"].items()
            }
            for ref in refs.values():
                store.verify(ref)
            execution = ExecutionResult.model_validate_json(store.read_bytes(refs["execution"]))
            counts = None
            if "results" in refs:
                if refs["results"].kind != ArtifactKind.RESULTS_XML:
                    raise ConfigurationError("阶梯结果引用类型错误")
                try:
                    counts = parse_results_xml(store.path_of(refs["results"]))
                except SimulationResultError:
                    counts = None
            status = "TIMEOUT" if execution.timed_out else "ERROR"
            if counts is not None and not execution.timed_out:
                status = "PASS" if (execution.exit_code == 0 and counts.tests == expected_tests
                                    and counts.failures == 0 and counts.skipped == 0) else "FAIL"
            if "adapter_error" in refs and status == "PASS":
                status = "ERROR"
            coverage = None
            if all(
                name in refs for name in ("coverage_line", "coverage_toggle", "coverage_summary")
            ):
                report = parse_coverage(
                    store.path_of(refs["coverage_line"]),
                    store.path_of(refs["coverage_toggle"]),
                    store.path_of(refs["coverage_summary"]),
                )
                coverage = {"line": report.line.percent, "toggle": report.toggle.percent}
            rows.append({"level": LEVELS[design], "design": design, "test_id": test_id,
                "seed": seed, "repetition": repetition, "run_id": run["run_id"],
                "status": status, "flaky": case["flaky"],
                "counts": counts.model_dump() if counts else None, "coverage": coverage,
                "artifacts": run["artifacts"]})
    rows.sort(
        key=lambda row: (
            tuple(LEVELS).index(row["design"]), row["test_id"], row["seed"], row["repetition"]
        )
    )
    return {"batch_id": batch_id, "rows": rows,
            "blocked": not rows or any(row["status"] != "PASS" or row["flaky"] for row in rows)}


def ladder_table(report: dict[str, Any]) -> str:
    lines = ["| 阶梯 | 设计/测试集 | seed/重复 | 状态 | tests/failures/skipped | line/toggle % |",
             "|---|---|---|---|---|---|"]
    for row in report["rows"]:
        counts, coverage = row["counts"], row["coverage"]
        count_text = (
            "/".join(str(counts[name]) for name in ("tests", "failures", "skipped"))
            if counts
            else "缺失"
        )
        coverage_text = (
            f'{coverage["line"]}/{coverage["toggle"]}' if coverage is not None else "未采集"
        )
        status = "FLAKY" if row["flaky"] else row["status"]
        lines.append(
            f'| {row["level"]} | {row["design"]}/{row["test_id"]} | '
            f'{row["seed"]}/{row["repetition"]} | {status} | {count_text} | {coverage_text} |'
        )
    return "\n".join(lines)
