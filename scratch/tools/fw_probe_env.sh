#!/usr/bin/env bash
# Probe toolchain availability and locate existing enhanced-v1 real-run fixtures.
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
PY=/home/aw/.venvs/cda/bin/python

echo "===== A. toolchain ====="
command -v verilator || echo "verilator: NOT on PATH"
command -v make || echo "make: NOT on PATH"
$PY -c "import cocotb; print('cocotb', cocotb.__version__)" 2>&1 | tail -1

echo
echo "===== B. eda prefix helper ====="
$PY - <<'PYEOF'
from pathlib import Path
from app.runtime.env import eda_bin, eda_prefix
print("eda_prefix:", eda_prefix())
print("eda_bin:", eda_bin())
for name in ("verilator", "make", "cocotb-config"):
    hit = None
    for base in (eda_bin(), Path("/usr/bin"), Path("/usr/local/bin")):
        cand = base / name
        if cand.is_file():
            hit = cand
            break
    print(f"{name}: {hit}")
PYEOF

echo
echo "===== C. enhanced-v1 runner usage in tests ====="
grep -rn 'enhanced-v1' tests --include=*.py 2>/dev/null | grep -v __pycache__ | head -25

echo
echo "===== D. who calls runner.run with a bundle ====="
grep -rn 'verification_package=' tests --include=*.py 2>/dev/null | grep -v __pycache__ | head -20

echo
echo "===== E. requires_verilator usage ====="
grep -rln 'requires_verilator' tests scripts 2>/dev/null | grep -v __pycache__ | head -20
