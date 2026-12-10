#!/usr/bin/env python3
"""Count testcase/failure/error/skipped in the real evidence XMLs on disk.
No external deps; reads only files already produced by real executions."""
from __future__ import annotations
import re, sys
from pathlib import Path

ROOT = Path("/mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scratch")
files = []
files += sorted(ROOT.glob("mr4_*.xml"))
files += [ROOT / "browser_child_results.xml", ROOT / "browser_parent_results.xml",
          ROOT / "seed_parent_f9c36224e548410ca5106e58663847c4.xml"]
# live evidence child/parent xml paths from the json records
import json
for j in ("p5_live_evidence_bug_write_when_full.sv.json", "p5_live_evidence_bug_reset_keeps_dout.sv.json"):
    d = json.loads((ROOT / j).read_text())
    files += [Path(d["child_results_xml"]), Path(d["failed_results_xml"])]

for f in files:
    if not f.exists():
        print(f"MISSING {f.name}")
        continue
    b = f.read_bytes()
    tc = len(re.findall(rb"<testcase\b", b))
    fail = len(re.findall(rb"<failure\b", b))
    err = len(re.findall(rb"<error\b", b))
    skip = len(re.findall(rb"<skipped\b", b))
    verdict = "PASS" if (fail == 0 and err == 0 and tc > 0) else ("FAILED" if tc else "?")
    print(f"{f.name:60s} tests={tc} failures={fail} errors={err} skipped={skip} -> {verdict}")
