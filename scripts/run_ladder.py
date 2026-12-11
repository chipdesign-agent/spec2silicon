"""设计阶梯正式入口：串行运行或从既有批次汇总，绝不自动更新基线。"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.errors import ChipDesignError
from app.persistence.regression_store import RegressionStore
from app.regression.evidence_history import recompute_evidence_status, summarize
from app.regression.ladder import ladder_table, summarize_ladder
from app.regression.service import DESIGNS, run_regression, select_cases
from app.runtime.isolation import eda_executor
from app.storage.artifact_store import ArtifactStore


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="L0–L4 串行回归，每个 seed 至少重复三次")
    parser.add_argument("--design", action="append", choices=DESIGNS)
    parser.add_argument("--test-id", action="append", choices=("visible", "hidden"))
    parser.add_argument("--seed", action="append", type=int)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--jobs", type=int, choices=(1,), default=1)
    parser.add_argument("--rtl", action="append", default=[], metavar="DESIGN=PATH")
    parser.add_argument("--coverage", action="store_true")
    parser.add_argument("--assertions", action="store_true")
    parser.add_argument("--batch", help="仅汇总已有封存批次，不启动工具")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--trusted", action="store_true", help="显式声明输入可信，允许配置本地隔离模式")
    parser.add_argument(
        "--evidence-status", action="store_true",
        help="只读补算历史批次的证据状态（不启动任何工具、不写回历史库）",
    )
    parser.add_argument("--db", help="配合 --evidence-status 指定回归库路径")
    args = parser.parse_args(argv)
    if args.evidence_status:
        if args.batch or args.design or args.test_id or args.seed or args.rtl \
                or args.coverage or args.assertions:
            parser.error("--evidence-status 不与运行或汇总参数混用")
        try:
            statuses = recompute_evidence_status(
                database_path=Path(args.db) if args.db else ROOT / "runs" / "regression.db",
                store=ArtifactStore(ROOT / "artifacts"),
            )
        except ChipDesignError as exc:
            print(json.dumps(exc.to_dict(), ensure_ascii=False), file=sys.stderr)
            return 2
        print(json.dumps(
            {"summary": summarize(statuses), "runs": [item.to_dict() for item in statuses]},
            ensure_ascii=False, indent=2,
        ))
        return 0
    if args.repeats < 3:
        parser.error("--repeats 至少为三次")
    if args.batch and (args.design or args.test_id or args.seed or args.rtl or args.coverage or args.assertions):
        parser.error("--batch 不与运行选择参数混用")
    designs = tuple(args.design or DESIGNS)
    overrides: dict[str, str] = {}
    for entry in args.rtl:
        design, separator, path = entry.partition("=")
        if not separator or not path or design not in designs or design in overrides:
            parser.error("--rtl 必须是选中设计的唯一 DESIGN=PATH")
        overrides[design] = path
    try:
        store = ArtifactStore(ROOT / "artifacts")
        database = RegressionStore(ROOT / "runs" / "regression.db", store)
        batch_id = args.batch
        if batch_id is None:
            cases = select_cases(designs, tuple(args.test_id or ("visible", "hidden")),
                                 tuple(args.seed or (20261112,)), overrides)
            executor, isolation = eda_executor(trusted=args.trusted)
            result = run_regression(cases=cases, executor=executor, store=store, database=database,
                                    repeats=args.repeats, coverage=args.coverage, assertions=args.assertions)
            batch_id = result["batch_id"]
            store.put_json(run_id=batch_id, name="isolation", payload=isolation.describe())
        report = summarize_ladder(database, store, batch_id)
        if args.batch is None:
            report["isolation"] = isolation.describe()
            store.put_json(run_id=batch_id, name="ladder", payload=report)
    except ChipDesignError as exc:
        print(json.dumps(exc.to_dict(), ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(report, ensure_ascii=False, indent=2) if args.json else ladder_table(report))
    return 1 if report["blocked"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
