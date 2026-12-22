"""Phase 11 §11.2-4 / §11.3-5 取证：基线历史 + runs/baseline.json 与 SQLite 权威记录的一致性。

基线 checksum 必须逐条对回真实 Artifact（`ArtifactStore.verify`），否则报不一致。
"""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app.models.artifacts import ArtifactRef  # noqa: E402
from app.storage.artifact_store import ArtifactStore  # noqa: E402

con = sqlite3.connect(ROOT / "runs" / "regression.db")
rows = con.execute("SELECT version,batch_id,ts,length(payload) FROM baseline ORDER BY version").fetchall()
print(f"baseline 版本数={len(rows)}")
for version, batch_id, ts, size in rows:
    print(f"  v{version} batch={batch_id} ts={ts} payload_bytes={size}")

latest = con.execute("SELECT payload FROM baseline ORDER BY version DESC LIMIT 1").fetchone()
if not latest:
    print("NO_BASELINE")
    raise SystemExit(1)
payload = json.loads(latest[0])
disk = ROOT / "runs" / "baseline.json"
disk_obj = json.loads(disk.read_text(encoding="utf-8"))
print(f"runs/baseline.json size={disk.stat().st_size} batch_id={disk_obj.get('batch_id')} "
      f"与最新 DB 记录一致={disk_obj == payload}")

artifacts = ArtifactStore(ROOT / "artifacts")
checked = 0
bad: list[str] = []
for key, entry in sorted(payload["cases"].items()):
    for run in entry["runs"]:
        for name, value in run["artifacts"].items():
            ref = ArtifactRef.model_validate(value)
            try:
                artifacts.verify(ref)
                checked += 1
            except Exception as exc:  # noqa: BLE001 - 取证脚本需要报告任何一条失败
                bad.append(f"{key}/{run['run_id'][:16]}/{name}: {exc}")
    print(f"  case={key} status={entry['status']} flaky={entry['flaky']} "
          f"checksum_test={entry['checksum_test']} checksum_rtl={entry['checksum_rtl']} "
          f"runs={len(entry['runs'])}")
print(f"artifact_verify_ok={checked} artifact_verify_failed={len(bad)}")
for item in bad[:10]:
    print(f"    BAD {item}")
