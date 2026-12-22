"""Read the newest Aquila ORFS record and authoritative artifact summaries."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from inspect_aster_physical import artifacts, db  # noqa: E402
from app.persistence.space_store import SpaceAdminStore  # noqa: E402
from app.persistence.orfs_run_store import OrfsRunStore  # noqa: E402

DESIGN = "1a5c77364d5c409a9fdf7f60be817bd6"
scope = SpaceAdminStore(db).resolve_workspace(
    "local", "p-6b93fd734cd9e014", "p-6b93fd734cd9e014"
)
runs = OrfsRunStore(db).list_recent(scope=scope, design_id=DESIGN, limit=10)
print("RUN_COUNT", len(runs), "SCOPE", scope, flush=True)
for run in runs[:1]:
    report = run.report
    print(json.dumps({
        "run_id": run.run_id,
        "status": run.status,
        "reason": run.reason,
        "revision_id": run.revision_id,
        "top_module": run.top_module,
        "params": run.params,
        "report_status": report.status if report else None,
        "report_reason": report.reason if report else None,
        "artifact_names": list(report.artifacts) if report else [],
        "signoff": report.signoff if report else None,
        "simulation_pass": report.simulation_pass if report else None,
    }, default=str, ensure_ascii=False))
    if not report:
        continue
    for name, ref in report.artifacts.items():
        if name == "request" or name.endswith("_execution"):
            payload = artifacts.read_authoritative_bytes(ref)
            try:
                data = json.loads(payload)
                if name == "request":
                    print("REQUEST", json.dumps({
                        "sandbox_resources": data.get("sandbox_resources"),
                        "clock_period_ns": data.get("clock_period_ns"),
                        "platform": data.get("platform"),
                        "top_module": data.get("top_module"),
                    }, ensure_ascii=False))
                else:
                    summary = {
                        "exit_code": data.get("exit_code"),
                        "argv": data.get("argv"),
                        "stdout_tail": str(data.get("stdout", ""))[-6000:],
                        "stderr_tail": str(data.get("stderr", ""))[-2500:],
                    }
                    print("EXECUTION", name, json.dumps(summary, ensure_ascii=False))
            except (UnicodeDecodeError, json.JSONDecodeError):
                print("EXECUTION_TEXT", name, payload.decode("utf-8", "replace")[-12000:])
