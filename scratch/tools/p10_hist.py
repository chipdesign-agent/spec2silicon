"""Phase 10 诊断：解开失败形式任务的 formal-history.zip，只读打印原生证据。

不重跑工具、不改任何文件；输出用于定性 ``engine_0/logfile.txt`` 缺失的真因。
"""
from __future__ import annotations

import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUNS = {
    "async_fifo_bmc": "run-20261213T082021Z-56de4d1d96cf4a849f233039c028ef4c",
    "apb_bmc": "run-20261213T082025Z-778301418c1a4176af7e96605d9278fa",
    "axi_lite_bmc": "run-20261213T082340Z-e81e18e1db9342b8ade241a3552908af",
    "uart_bmc": None,
}

for label, run in RUNS.items():
    if run is None:
        continue
    zip_path = ROOT / "artifacts" / run / "history" / "v0001" / "formal-history.zip"
    print(f"===== {label} :: {zip_path.name} ({zip_path.stat().st_size} B)")
    with zipfile.ZipFile(zip_path) as archive:
        names = archive.namelist()
        print(f"  entries={len(names)}")
        for name in sorted(names):
            print(f"    {name}  {archive.getinfo(name).file_size}")
        for name in names:
            if name.endswith("status") or "error" in name.lower() or name.endswith(".log"):
                text = archive.read(name).decode("utf-8", "replace")
                print(f"  --- [{name}] ---")
                print("\n".join(text.splitlines()[-25:]))
    print()
