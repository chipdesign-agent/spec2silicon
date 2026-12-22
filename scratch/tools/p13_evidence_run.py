"""P13 真实取证：改动后 golden 不回归、失败时两份证据都真实产出。

只读仓库资产，不改任何 RTL / 参考模型 / 期望值 / 隐藏测试。
每条用例都跑真实 Verilator + cocotb，结论只来自 results.xml 与落盘证据文件。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.runtime.isolation import eda_executor  # noqa: E402
from app.storage.artifact_store import ArtifactStore  # noqa: E402
from app.tools.eda.cocotb_runner import CocotbRunner  # noqa: E402

#: (标签, 设计, RTL 相对路径, 测试台相对路径, 登记用例数)
CASES = (
    ("fifo-golden", "fifo", "rtl/fifo.sv", "verification/fifo_test.py", 7),
    ("fifo-bug", "fifo", "bugs/bug_fwft_dout.sv", "verification/fifo_test.py", 7),
    ("async-bug", "async_fifo", "bugs/read_empty.sv", "verification/async_fifo_test.py", 1),
)


def _describe(run, label: str, design: str) -> dict[str, object]:
    directory = run.results_path.parent
    record: dict[str, object] = {
        "case": label,
        "design": design,
        "verdict": run.summary.verdict.value,
        "counts": run.summary.counts.model_dump(mode="json"),
        "expected_tests": run.summary.expected_tests,
        "window_ref": run.failure_window is not None,
        "window_error": run.failure_window_error,
        "trace_ref": run.cycle_trace is not None,
        "trace_error": run.cycle_trace_error,
        "dir": str(directory),
    }
    window = directory / "failure_context.json"
    trace = directory / "cycle_trace.json"
    if window.is_file():
        payload = json.loads(window.read_text(encoding="utf-8"))
        last = payload["samples"][-1]
        record["window_kind"] = payload["failure_kind"]
        record["window_visibility"] = payload["visibility"]
        record["window_samples"] = len(payload["samples"])
        record["window_failure_cycle"] = payload["failure_cycle"]
        record["window_signals"] = sorted(last["signals"])
        record["window_last"] = last["signals"]
    if trace.is_file():
        payload = json.loads(trace.read_text(encoding="utf-8"))
        record["trace_source"] = payload["source"]
        record["trace_visibility"] = payload["visibility"]
        record["trace_records"] = len(payload["cycles"])
        record["trace_failure_cycle"] = payload["failure_cycle"]
        record["trace_last_inputs"] = sorted(payload["cycles"][-1]["inputs"])
        record["trace_last_observed"] = sorted(payload["cycles"][-1]["observed"])
    return record


def main() -> int:
    executor, isolation = eda_executor(trusted=True)
    store = ArtifactStore(ROOT / "artifacts")
    print("ISOLATION", json.dumps(isolation.describe(), ensure_ascii=False), flush=True)
    for label, design, rtl, bench, expected in CASES:
        example = ROOT / "examples" / design
        runner = CocotbRunner(executor, store, example_dir=example, design=design)
        run = runner.run(
            run_id=f"p13-{label}", rtl=str(example / rtl), seed=20261112,
            testbench=str(example / bench), expected_tests=expected,
        )
        print("CASE", json.dumps(_describe(run, label, design), ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
