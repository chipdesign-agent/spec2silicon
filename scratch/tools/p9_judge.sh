#!/usr/bin/env bash
# Phase 9 第 20 段：sby v0.70 status 文件写法源码取证 + 用真实 .il/日志跑仓库判读函数。
LOG=/home/aw/cda-p9-judge.log
EV=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scratch/p9_evidence
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
PY=/home/aw/.venvs/cda/bin/python
WORK=/home/aw/cda-p9-manual
mkdir -p "$EV"
: > "$LOG"
echo "===== sby installed source: how status is written =====" >> "$LOG"
docker run --rm --entrypoint bash cda-eda:formal -c '
  ls -1 /usr/local/bin | grep -E "sby|yosys" ;
  echo "-- grep status in sby.py --";
  grep -n "status" /usr/local/bin/sby.py | head -30 ;
  echo "-- grep status_file / PASS in sby_core.py --";
  grep -n "status_file\|\"PASS\"\|PASS \|statuswrite\|def status" /usr/local/bin/sby_core.py | head -40 ;
' >> "$LOG" 2>&1

echo "===== copy real evidence =====" >> "$LOG"
cp "$WORK/formal/fifo_bmc/src/assertion_inventory.il" "$EV/assertion_inventory.il" 2>>"$LOG"
cp "$WORK/formal/fifo_bmc/status" "$EV/bmc_status" 2>>"$LOG"
cp "$WORK/formal/fifo_bmc/engine_0/logfile.txt" "$EV/bmc_logfile.txt" 2>>"$LOG"
cp "$WORK/formal/fifo_prove/status" "$EV/prove_status" 2>>"$LOG"
cp "$WORK/formal/fifo_prove/engine_0/logfile_basecase.txt" "$EV/prove_logfile_basecase.txt" 2>>"$LOG"
cp "$WORK/formal/fifo_prove/engine_0/logfile_induction.txt" "$EV/prove_logfile_induction.txt" 2>>"$LOG"
cp "$WORK/formal/fifo_cover/status" "$EV/cover_status" 2>>"$LOG"
cp "$WORK/formal/fifo_cover/engine_0/logfile.txt" "$EV/cover_logfile.txt" 2>>"$LOG"
ls -l "$EV" >> "$LOG" 2>&1
sha256sum "$EV"/* >> "$LOG" 2>&1

echo "===== run repo judgement functions on real bytes =====" >> "$LOG"
cd "$REPO" && "$PY" - <<'PY' >> "$LOG" 2>&1
from pathlib import Path
from app.tools.eda.sby import (
    verify_assertion_inventory, verify_assertion_locations, verify_native_status,
)
ev = Path("scratch/p9_evidence")
sva = Path("examples/fifo/formal/fifo_sva.sv").read_text("utf-8")
inv = (ev / "assertion_inventory.il").read_text("utf-8")
counts = verify_assertion_inventory(sva, inv)
print("labels:", len(counts["labels"]), "assert:", counts["assertions"], "cover:", counts["covers"])
print("rtlil cells:", len(counts["rtlil_cells"]))
verify_assertion_locations("fifo", counts, inv)
print("locations: OK")
bmc_log = (ev / "bmc_logfile.txt").read_text("utf-8")
print("bmc status raw:", repr((ev / "bmc_status").read_text("utf-8")))
try:
    print("bmc verdict:", verify_native_status((ev / "bmc_status").read_text("utf-8"), bmc_log, "bmc",
                                               expected_covers=counts["covers"]))
except Exception as exc:
    print("bmc judge error:", type(exc).__name__, exc)
prove_log = ((ev / "prove_logfile_basecase.txt").read_text("utf-8")
             + "\n" + (ev / "prove_logfile_induction.txt").read_text("utf-8"))
print("prove status raw:", repr((ev / "prove_status").read_text("utf-8")))
try:
    print("prove verdict:", verify_native_status((ev / "prove_status").read_text("utf-8"), prove_log, "prove"))
except Exception as exc:
    print("prove judge error:", type(exc).__name__, exc)
cover_log = (ev / "cover_logfile.txt").read_text("utf-8")
print("cover status raw:", repr((ev / "cover_status").read_text("utf-8")))
try:
    print("cover verdict:", verify_native_status((ev / "cover_status").read_text("utf-8"), cover_log, "cover",
                                                 expected_covers=counts["covers"]))
except Exception as exc:
    print("cover judge error:", type(exc).__name__, exc)
import re
print("cover reached:", re.findall(r"Reached cover statement at (.+?)(?: in step|$)", cover_log, re.M))
PY
echo "JUDGE_DONE" >> "$LOG"
cat "$LOG"
