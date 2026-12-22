"""Phase 9 §9.4-1：用正式入口把真实探测输出追加登记进 COMPAT.md。

不手填任何版本：报告只来自 ``probe_formal_environment`` 的实际执行，原始 JSON
先独占写入工作区，再由 ``append_compat_record`` 校验字节一致后追加。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.runtime.isolation import eda_executor
from app.runtime.workspace import RunWorkspace, repository_root
from app.tools.eda.formal_environment import PROBES, append_compat_record, probe_formal_environment


def main() -> int:
    executor, _isolation = eda_executor()
    workspace = RunWorkspace.create("probe")
    with workspace.active():
        report = probe_formal_environment(executor.for_workspace(workspace.path))
    evidence = workspace.path / "environment.json"
    with evidence.open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    append_compat_record(report, evidence)
    summary = {
        "status": report["status"], "isolation": report["isolation"], "image": report["image"],
        "captured_at": report["captured_at"], "combination_verified": report["combination_verified"],
        "evidence": str(evidence.relative_to(repository_root())),
        "probes": [
            {"key": record["key"], "status": record["status"],
             "exit": record["execution"]["exit_code"],
             "argv": record["execution"]["argv"][-3:],
             "head": next((line for line in (
                 (record["execution"]["stdout"] + record["execution"]["stderr"]).splitlines()
             ) if line.strip()), "")}
            for record in report["probes"]
        ],
    }
    assert {item["key"] for item in report["probes"]} == set(PROBES)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if report["status"] == "OK" else 1


if __name__ == "__main__":
    raise SystemExit(main())
