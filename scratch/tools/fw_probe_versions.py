"""Probe: 同一 name 两个版本时，重复 path_of 是否稳定（只读探针，不改任何产品代码）。"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

REPO = Path("/mnt/c/Users/aw/IdeaProjects/chipdesign-agent")
sys.path.insert(0, str(REPO))

from app.models.enums import ArtifactKind  # noqa: E402
from app.storage.artifact_store import ArtifactStore  # noqa: E402

root = REPO / "scratch" / "pytest-evidence" / "probe-version"
shutil.rmtree(root, ignore_errors=True)
store = ArtifactStore(root)
run_id = "probe-version"
v1 = store.put_bytes(run_id=run_id, name="fifo_results", data=b"<a/>",
                     kind=ArtifactKind.RESULTS_XML, filename="results.xml")
v2 = store.put_bytes(run_id=run_id, name="fifo_results", data=b"<b/>",
                     kind=ArtifactKind.RESULTS_XML, filename="results.xml")
print("v1:", v1.version, v1.relative_path)
print("v2:", v2.version, v2.relative_path)
for round_index in range(3):
    for ref in (v1, v2):
        path = store.path_of(ref)
        print(f"round {round_index} v{ref.version} -> {path} exists={path.is_file()}")
print("tree:", sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file()))
