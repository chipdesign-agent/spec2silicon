"""Phase 9 §9.4-5：把 M01/M07 变异作为候选 RTL 交给正式 SbyRunner，验证断言真能抓错。

golden 文件全程不被改写：变异字节只进 ArtifactStore 与独立工作区（AGENTS.md 红线 6）。
结论只读 SBY 原生 status 与 engine_0 日志，不看退出码。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.models.enums import ArtifactKind
from app.runtime.isolation import eda_executor
from app.runtime.workspace import RunWorkspace, repository_root
from app.storage.factory import StorageSettings
from app.tools.eda.probe import probe_environment
from app.tools.eda.sby import SbyRunner

#: 变异锚点必须与 golden 逐字一致；锚点数不为 1 就直接失败，不做模糊替换。
MUTANTS = {
    "M01": (
        "assign full  = (count == CNT_W'(DEPTH));",
        "assign full  = (count == CNT_W'(DEPTH - 1));",
    ),
    "M07": (
        "                2'b10:   count <= count + 1'b1;",
        "                2'b10, 2'b11: count <= count + 1'b1;",
    ),
}


def main() -> int:
    executor, _isolation = eda_executor()
    store = StorageSettings.from_env().build_store(repository_root() / "artifacts")
    probe_ws = RunWorkspace.create("probe")
    with probe_ws.active():
        environment = probe_environment(executor.for_workspace(probe_ws.path))
    print(f"formal_status={environment.formal_status} image={environment.image}", file=sys.stderr)
    golden_path = repository_root() / "examples" / "fifo" / "rtl" / "fifo.sv"
    golden = golden_path.read_text(encoding="utf-8")
    rows: list[dict[str, object]] = []
    for mutant_id, (before, after) in MUTANTS.items():
        if golden.count(before) != 1:
            raise SystemExit(f"{mutant_id}: 锚点在 golden 中出现 {golden.count(before)} 次")
        run_id = f"p9{mutant_id}"
        ref = store.put_bytes(
            run_id=run_id, name=f"mutant_{mutant_id}", data=golden.replace(before, after).encode("utf-8"),
            kind=ArtifactKind.RTL, filename="fifo.sv",
        )
        report = SbyRunner(executor, store).run(
            "fifo_bmc", run_id=run_id, environment=environment, rtl=ref,
        )
        traces = [item.filename for item in report.trace_artifacts]
        rows.append({
            "mutant": mutant_id, "tool_status": report.tool_status.value, "status": report.status,
            "assertions": report.assertion_count, "covers": report.cover_count,
            "traces": traces, "vcd": sorted(name for name in traces if name.endswith(".vcd")),
            "archive_files": report.archive_files, "archive_bytes": report.archive_bytes,
            "archive_complete": report.archive_complete, "workspace": report.workspace,
            "reason": report.reason,
        })
    print(json.dumps(rows, ensure_ascii=False, indent=2))
    return 0 if all(row["status"] == "FAIL" and row["vcd"] for row in rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
