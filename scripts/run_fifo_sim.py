"""运行 FIFO 仿真并打印真实计数（Phase 2 命令行入口）。

结论只来自 ``examples/fifo/out/<tag>/results.xml``：
* 没有 results.xml → 直接报错退出（绝不返回"通过"）；
* 有 results.xml → 打印 counts 与 verdict，PASS/FAIL 由计数推导。

用法（WSL 内）：
    ~/.venvs/cda/bin/python scripts/run_fifo_sim.py --rtl rtl/fifo.sv --seed 20261112
    ~/.venvs/cda/bin/python scripts/run_fifo_sim.py --rtl bugs/bug_fwft_dout.sv
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.errors import SimulationResultError  # noqa: E402
from app.observability.logging import configure_logging  # noqa: E402
from app.runtime.env import with_eda_on_path  # noqa: E402
from app.runtime.process import PASSTHROUGH_ENV, ProcessExecutor  # noqa: E402
from app.runtime.whitelist import CommandRegistry  # noqa: E402
from app.storage.artifact_store import ArtifactStore  # noqa: E402
from app.tools.eda.cocotb_runner import CocotbRunner  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    import os

    parser = argparse.ArgumentParser(description="运行 FIFO cocotb 仿真并输出 results.xml 计数")
    parser.add_argument("--rtl", default="rtl/fifo.sv", help="相对 examples/fifo 的 RTL 路径")
    parser.add_argument("--seed", type=int, default=20261112)
    parser.add_argument("--assertions", action="store_true", help="复用形式 bind 检查器")
    parser.add_argument("--run-id", default="run-fifo-cli")
    parser.add_argument("--expected-tests", type=int, default=None)
    parser.add_argument(
        "--waves",
        action="store_true",
        help="打开 Verilator --trace 拓波形（拿不到 dump.vcd 就报错）",
    )
    parser.add_argument("--store", type=Path, default=REPO_ROOT / "artifacts")
    parser.add_argument("--json", type=Path, default=None, help="把摘要写入 JSON 文件")
    parser.add_argument("--timeout", type=float, default=1800.0)
    args = parser.parse_args(argv)

    configure_logging()
    base_env = {key: os.environ[key] for key in PASSTHROUGH_ENV if key in os.environ}
    executor = ProcessExecutor(
        CommandRegistry(), base_env=with_eda_on_path(base_env), default_cwd=REPO_ROOT
    )
    store = ArtifactStore(args.store)
    runner = CocotbRunner(executor, store, example_dir=REPO_ROOT / "examples" / "fifo")

    try:
        run = runner.run(
            run_id=args.run_id,
            rtl=args.rtl,
            seed=args.seed,
            expected_tests=args.expected_tests,
            timeout_s=args.timeout,
            waves=args.waves,
            assertions=(REPO_ROOT / "examples/fifo/formal/fifo_sva.sv")
            if args.assertions else None,
        )
    except SimulationResultError as exc:
        print(json.dumps(exc.to_dict(), ensure_ascii=False, indent=2), file=sys.stderr)
        return 2

    summary = run.summary
    payload = {
        "design": summary.design,
        "rtl": args.rtl,
        "seed": summary.seed,
        "tests": summary.counts.tests,
        "failures": summary.counts.failures,
        "skipped": summary.counts.skipped,
        "verdict": summary.verdict.value,
        "results_xml": summary.results_xml.uri,
        "results_checksum": summary.results_xml.checksum,
        "log": summary.log.uri if summary.log else None,
        "duration_s": round(summary.duration_s, 3),
        "trace": str(run.trace_path) if run.trace_path else None,
        "waveform": summary.waveform.uri if summary.waveform else None,
        "waveform_checksum": summary.waveform.checksum if summary.waveform else None,
    }
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    print(text)
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(text + "\n", encoding="utf-8")

    return 0 if summary.verdict.value == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
