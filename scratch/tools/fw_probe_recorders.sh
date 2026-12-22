#!/usr/bin/env bash
# Who drives which recorder in production suites?
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1

echo "===== A. fifo verification modules ====="
for f in examples/fifo/verification/*.py examples/fifo/verification_hidden/*.py; do
  [ -f "$f" ] || continue
  echo "## $f"
  grep -n 'import\|CycleDriver\|CycleBench\|FailureRecorder' "$f" | head -14
  echo
done

echo "===== B. users of app.verification.drivers (CycleDriver) ====="
grep -rln "app.verification.drivers" examples app tests scripts 2>/dev/null | grep -v __pycache__ | sort

echo
echo "===== C. users of packages.drivers (CycleBench) ====="
grep -rln "packages.drivers" examples app tests scripts 2>/dev/null | grep -v __pycache__ | sort

echo
echo "===== D. how the recipe passes TEST_MODULE / VERIF_DIR ====="
grep -n "TEST_MODULE\|VERIF_DIR\|PYTHONPATH" app/tools/eda/simulation.mk app/tools/eda/build.py 2>/dev/null | head -20

echo
echo "===== E. runner argv construction around make invocation ====="
grep -n "positionals\|make.run\|test_module\|bench_path" app/tools/eda/cocotb_runner.py | sed -n '1,40p'
