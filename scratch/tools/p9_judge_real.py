"""Phase 9：用修正后的判读函数直接判读 2026-12-13 抓回的真实原生字节。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, "/mnt/c/Users/aw/IdeaProjects/chipdesign-agent")

from app.tools.eda.sby import (  # noqa: E402
    cover_hit_lines,
    parse_native_status,
    verify_assertion_inventory,
    verify_assertion_locations,
    verify_native_status,
)

EVIDENCE = Path("/mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scratch/p9_evidence")

sva = Path("/mnt/c/Users/aw/IdeaProjects/chipdesign-agent/examples/fifo/formal/fifo_sva.sv").read_text("utf-8")
inventory = (EVIDENCE / "assertion_inventory.il").read_text("utf-8")
counts = verify_assertion_inventory(sva, inventory)
verify_assertion_locations("fifo", counts, inventory)
print(f"inventory: labels={len(counts['labels'])} assert={counts['assertions']} "
      f"cover={counts['covers']} cells={len(counts['rtlil_cells'])}")

cases = [
    ("bmc", "bmc_status", ["bmc_logfile.txt"]),
    ("prove", "prove_status", ["prove_logfile_basecase.txt", "prove_logfile_induction.txt"]),
    ("cover", "cover_status", ["cover_logfile.txt"]),
]
for mode, status_name, log_names in cases:
    status_text = (EVIDENCE / status_name).read_text("utf-8")
    log = "\n".join((EVIDENCE / name).read_text("utf-8") for name in log_names)
    verdict, retcode = parse_native_status(status_text)
    covers = counts["covers"] if mode == "cover" else 5
    result = verify_native_status(status_text, log, mode, expected_covers=covers)
    print(f"{mode}: raw={status_text!r} parsed=({verdict}, {retcode}) -> verdict={result} "
          f"cover_lines={len(cover_hit_lines(log))}")
