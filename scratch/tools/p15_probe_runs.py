#!/usr/bin/env python3
"""只读复核浏览器走查留下的真实记录：Run 列表、阶段状态、仿真计数、补丁提案。

凭据只从一次性 MySQL 容器环境读回，不打印、不落盘。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from p15_probe_run import database_connection  # noqa: E402


def main() -> int:
    conn = database_connection()
    with conn.cursor() as cur:
        cur.execute("SELECT run_id,design_id,revision_id,top_module,platform,status,created_at,reason,params_json,report_json "
                    "FROM platform_orfs_runs ORDER BY created_at")
        physical = cur.fetchall()
        print(f"ORFS Run 总数 = {len(physical)}")
        for row in physical:
            report = row["report_json"]
            params = row["params_json"]
            print(f"  ORFS {row['run_id']} design={row['design_id']} rev={row['revision_id']} "
                  f"top={row['top_module']} platform={row['platform']} status={row['status']} "
                  f"created={row['created_at']} report={bool(report)} reason={row['reason'][:100]!r}")
            if params:
                import json
                data = json.loads(params)
                print(f"    params keys={sorted(data)} rtl_path={data.get('rtl_path')} "
                      f"clock={data.get('clock_port')} period_ns={data.get('clock_period_ns')} "
                      f"utilization={data.get('core_utilization')} image={data.get('expected_image')}")
            if report:
                import json
                data = json.loads(report)
                ppa = data.get("ppa") or {}
                print(f"    report status={data.get('status')} signoff={data.get('signoff')} "
                      f"simulation_pass={data.get('simulation_pass')} area={ppa.get('core_area_um2')} "
                      f"setup={ppa.get('setup_ws_ns')} hold={ppa.get('hold_ws_ns')} "
                      f"power={ppa.get('power_total_w')} drc={data.get('route_drc_violations')}")
        cur.execute("SELECT run_id, state, workflow_id, created_at FROM platform_unified_runs "
                    "ORDER BY created_at")
        runs = cur.fetchall()
        print(f"Run 总数 = {len(runs)}")
        for row in runs:
            print(f"  {row['run_id']} {row['state']:<9} wf={row['workflow_id']} "
                  f"created={row['created_at']}")

        cur.execute("SELECT run_id, stage_id, state, reason FROM platform_unified_stages "
                    "ORDER BY run_id")
        for row in cur.fetchall():
            print(f"  STAGE {row['run_id'][:12]} {row['stage_id']} {row['state']} "
                  f"reason={row['reason']}")

        cur.execute("SELECT attempt_id, command_key, container_execution_id "
                    "FROM platform_unified_tool_executions")
        rows = cur.fetchall()
        print(f"容器执行登记行数 = {len(rows)}")
        for row in rows[:6]:
            print(f"  {row['command_key']} container={str(row['container_execution_id'])[:24]}")

        cur.execute("SELECT run_id, stage_id, container_execution_id, publication_json "
                    "FROM platform_unified_stage_publications")
        for row in cur.fetchall():
            print(f"  PUB {row['run_id'][:12]}/{row['stage_id']} "
                  f"container={str(row['container_execution_id'])[:20]} json_len={len(row['publication_json'])}")

        if _has_table(cur, "platform_patch_proposals"):
            cur.execute("SELECT proposal_id, run_id, state, design_id "
                        "FROM platform_patch_proposals ORDER BY created_at")
            for row in cur.fetchall():
                print(f"  PROPOSAL {row['proposal_id']} run={row['run_id'][:12]} "
                      f"state={row['state']} design={row['design_id']}")
    conn.close()
    return 0


def _has_table(cur, name: str) -> bool:
    cur.execute("SHOW TABLES LIKE %s", (name,))
    return cur.fetchone() is not None


if __name__ == "__main__":
    raise SystemExit(main())
