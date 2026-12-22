#!/usr/bin/env bash
# Inventory existing buggy RTL samples usable to force a real enhanced-v1 mismatch.
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1

echo "===== A. bugs directories ====="
find examples -maxdepth 3 -type d -name 'bugs*' | sort
echo
find examples -path '*bugs*' -name '*.sv' | sort

echo
echo "===== B. enhanced golden rtl files ====="
ls -l examples/fifo/verification_packages/enhanced_v1/rtl/ \
      examples/apb/verification_packages/enhanced_v1/rtl/ \
      examples/axi_lite/verification_packages/enhanced_v1/rtl/ 2>&1 | head -30

echo
echo "===== C. store_registered_bundle definition ====="
grep -rn "def store_registered_bundle" -A 22 app | grep -v __pycache__ | head -34

echo
echo "===== D. who imports store_registered_bundle ====="
grep -rn "store_registered_bundle" app tests scripts 2>/dev/null | grep -v __pycache__ | head -12
