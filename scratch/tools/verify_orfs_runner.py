"""真实 ORFS 容器内的 :class:`OrfsRunner` 端到端验证（Phase 12 闭环）。

在 WSL 内执行（必须在 Linux 侧：沙箱同路径 bind 策略拒绝 os.name == "nt"）::

    python -m scratch.tools.verify_orfs_runner

环境变量由 ``scratch/run_verify_orfs.sh`` 设定：``EDA_ISOLATION=docker``、
``EDA_DOCKER_IMAGE=openroad/orfs:latest``、``CDA_RESOURCE_PROFILE=large``、
``CDA_WORK_DIR``（WSL 原生 ext4，避开 drvfs）。

本脚本不伪造任何结论：只打印 Runner 真实返回的 :class:`OrfsReport`。
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from app.runtime.isolation import eda_executor
from app.runtime.workspace import repository_root
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.orfs import OrfsRunner


def main() -> int:
    repo = repository_root()
    rtl_path = repo / "examples" / "fifo" / "rtl" / "fifo.sv"
    rtl_source = rtl_path.read_bytes()
    print(f"RTL: {rtl_path} ({len(rtl_source)} bytes)")

    # 生产入口：默认 Docker + 不可信输入 fail-closed，仓库只读挂载。
    executor, plan = eda_executor(trusted=False)
    print("PLAN:", json.dumps(plan.describe(), ensure_ascii=False, indent=2))

    work_dir = Path(os.environ.get("CDA_WORK_DIR", str(repo / "scratch")))
    store = ArtifactStore(work_dir / "orfs-verify-artifacts")

    runner = OrfsRunner(executor, store)
    report = runner.run(
        rtl_source=rtl_source,
        top="fifo",
        platform="sky130hd",
        clock_port="clk",
        clock_period_ns=10.0,
        core_utilization=40,
        untrusted=True,
        timeout_s=3600.0,
    )

    print("=" * 70)
    print("STATUS      :", report.status)
    print("REASON      :", report.reason)
    print("RUN_ID      :", report.run_id)
    print("ISOLATION   :", report.isolation)
    print("SIGNOFF     :", report.signoff)
    print("SIM_PASS    :", report.simulation_pass)
    print("TIMING_SCOPE:", report.timing_scope)
    print("DRC_SCOPE   :", report.drc_scope)
    print("DRC_COUNT   :", report.route_drc_violations)
    print("PPA         :", json.dumps(
        report.ppa.model_dump() if report.ppa is not None else None, indent=2,
    ))
    print("ARTIFACTS   :")
    for name, ref in sorted(report.artifacts.items()):
        print(f"  {name:32s} {ref.checksum} {ref.size_bytes}B")
    print("=" * 70)
    return 0 if report.status == "OK" else 1


if __name__ == "__main__":
    sys.exit(main())
