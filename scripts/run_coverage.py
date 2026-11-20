"""覆盖率独立入口，不加载 .env，不调用 LLM；仿真与质量结论分别输出。"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.errors import ChipDesignError  # noqa: E402
from app.models.coverage import CoverageThresholds  # noqa: E402
from app.models.enums import IsolationMode, Phase, Verdict  # noqa: E402
from app.runtime.env import with_eda_on_path  # noqa: E402
from app.runtime.isolation import resolve_sandbox  # noqa: E402
from app.runtime.process import ProcessExecutor  # noqa: E402
from app.storage.artifact_store import ArtifactStore  # noqa: E402
from app.tools.eda.coverage import CoverageRunner, check_quality  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--example-dir", type=Path, default=ROOT / "examples/fifo")
    parser.add_argument("--rtl", default="rtl/fifo.sv")
    parser.add_argument("--testbench", default="verification/fifo_test.py")
    parser.add_argument("--expected-tests", type=int, required=True)
    parser.add_argument("--seed", type=int, default=20261112)
    parser.add_argument("--timeout", type=float, default=1800)
    parser.add_argument("--isolation", choices=["none", "docker"], default=None)
    parser.add_argument("--eda-env", default=None)
    parser.add_argument("--line-min", type=float)
    parser.add_argument("--toggle-min", type=float)
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)
    try:
        thresholds = None
        if args.line_min is not None or args.toggle_min is not None:
            thresholds = CoverageThresholds(line_min=args.line_min, toggle_min=args.toggle_min)
        executor = ProcessExecutor(base_env=with_eda_on_path(os.environ), default_cwd=ROOT)
        requested = IsolationMode(args.isolation) if args.isolation else None
        # 请求 Docker 时绝不静默回退；none 仅用于本地可信测试开发。
        plan = resolve_sandbox(executor, requested=requested, require=True)
        runner = CoverageRunner(
            executor,
            ArtifactStore(ROOT / "artifacts", phase=Phase.PHASE_8),
            repo_root=ROOT,
            example_dir=args.example_dir,
            sandbox=plan,
            eda_env=args.eda_env,
        )
        run = runner.run(
            rtl=args.rtl,
            testbench=args.testbench,
            seed=args.seed,
            expected_tests=args.expected_tests,
            timeout_s=args.timeout,
        )
        payload = run.model_dump(mode="json")
        quality = check_quality(run.report, thresholds) if thresholds else None
        payload["quality"] = quality.model_dump(mode="json") if quality else None
        destination = Path(run.run_dir) / "report.json"
        with destination.open("x", encoding="utf-8") as stream:
            json.dump(payload, stream, ensure_ascii=False, indent=2)
        if args.verbose:
            print(run.execution.combined_output)
        print(
            json.dumps(
                {
                    "report_path": str(destination),
                    "run_id": run.run_id,
                    "isolation": run.isolation,
                    "exit_code": run.execution.exit_code,
                    "duration_s": run.execution.duration_s,
                    "counts": run.counts.model_dump(),
                    "simulation_verdict": run.simulation_verdict.value,
                    "line": run.report.line.model_dump(),
                    "toggle": run.report.toggle.model_dump(),
                    "coverage_dat_bytes": run.coverage_dat_bytes,
                    "quality": payload["quality"],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return int(
            run.execution.exit_code != 0
            or run.simulation_verdict is not Verdict.PASS
            or (quality is not None and not quality.passed)
        )
    except ChipDesignError as exc:
        print(json.dumps(exc.to_dict(), ensure_ascii=False))
        return 2
    except ValueError as exc:
        parser.error(str(exc))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
