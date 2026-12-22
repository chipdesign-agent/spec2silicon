"""Phase 11 §11.3-2 取证：regression.db 行数与实际执行次数一致、checksum 与 Artifact 一致。

判定口径（全部只读）：
1. 每个批次的 ``run`` 行数 == manifest 用例数 * repeats（清单里计划 = 真实登记）。
2. 每行都带 ``execution`` 引用，即真实执行产生的 execution.json；引用指向的文件
   逐一 ``ArtifactStore.verify``，不允许有凭空登记的行。
3. ``checksum_rtl`` / ``checksum_test`` == 该行 artifacts 里 rtl/test 引用的 checksum，
   且 == 仓库源文件的真实 sha256（脚本内给出源文件路径清单后逐一对齐）。
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app.models.artifacts import ArtifactRef  # noqa: E402
from app.storage.artifact_store import ArtifactStore  # noqa: E402

store = ArtifactStore(ROOT / "artifacts")
con = sqlite3.connect(ROOT / "runs" / "regression.db")

source_sha = {
    "sha256:" + hashlib.sha256(p.read_bytes()).hexdigest(): str(p.relative_to(ROOT))
    for p in [
        ROOT / "examples/async_fifo/rtl/async_fifo.sv",
        ROOT / "examples/async_fifo/bugs/full_compare.sv",
        ROOT / "examples/async_fifo/bugs/read_empty.sv",
        ROOT / "examples/async_fifo/bugs/flaky_jitter.sv",
        ROOT / "examples/async_fifo/verification/async_fifo_test.py",
        ROOT / "examples/async_fifo/verification_hidden/async_fifo_hidden_test.py",
    ]
}

batches = sys.argv[1:]
problems: list[str] = []
for batch_id in batches:
    batch = con.execute("SELECT manifest,repeats,completed,ts FROM batch WHERE batch_id=?",
                        (batch_id,)).fetchone()
    if batch is None:
        problems.append(f"{batch_id}: 批次不存在")
        continue
    manifest, repeats, completed, ts = batch
    planned = len(json.loads(manifest))
    rows = con.execute(
        "SELECT run_id,test_id,repetition,status,checksum_rtl,checksum_test,artifacts"
        " FROM run WHERE batch_id=?", (batch_id,)).fetchall()
    actual = len(rows)
    invocations = {
        (json.loads(r[6])["execution"]["run_id"], json.loads(r[6])["execution"]["name"],
         json.loads(r[6])["execution"]["version"]) for r in rows
        if "execution" in json.loads(r[6])
    }
    print(f"\nbatch={batch_id} ts={ts} completed={completed}")
    print(f"    planned_cases={planned} repeats={repeats} expected_rows={planned * repeats}"
          f" actual_rows={actual} rows_match={actual == planned * repeats}")
    print(f"    distinct_execution_artifacts={len(invocations)} "
          f"one_per_row={len(invocations) == actual}")
    per_status: dict[str, int] = {}
    for run_id, test_id, repetition, status, c_rtl, c_test, raw in rows:
        per_status[status] = per_status.get(status, 0) + 1
        refs = {key: ArtifactRef.model_validate(value) for key, value in json.loads(raw).items()}
        if "execution" not in refs:
            problems.append(f"{run_id}: 缺 execution 引用")
            continue
        try:
            store.verify(refs["execution"])
        except Exception as exc:  # noqa: BLE001
            problems.append(f"{run_id}: execution 引用校验失败 {exc}")
            continue
        for key, column in (("rtl", c_rtl), ("test", c_test)):
            if key not in refs:
                problems.append(f"{run_id}: 缺 {key} 引用")
            elif refs[key].checksum != column:
                problems.append(f"{run_id}: {key} 列 checksum 与引用不一致")
            elif store.read_bytes(refs[key]) != (
                ROOT / source_sha[column]).read_bytes():
                problems.append(f"{run_id}: {key} Artifact 内容与源文件不一致")
        if c_rtl not in source_sha or c_test not in source_sha:
            problems.append(f"{run_id}: checksum 未对应任何已知源文件")
    print(f"    status_counts={per_status}")
    print(f"    rtl_checksums={sorted({r[4][:20] for r in rows})}")
    print(f"    test_checksums={sorted({r[5][:20] for r in rows})}")
print(f"\nsource_file_identification:")
for digest, name in sorted(source_sha.items(), key=lambda kv: kv[1]):
    print(f"    {digest[:22]}… {name}")
print(f"\nproblems={len(problems)}")
for item in problems[:20]:
    print(f"    {item}")
