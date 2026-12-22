#!/usr/bin/env bash
# P6-f：补齐 ruff 证据（verify.py 用 --only 时跳过了 lint 阶段，必须单独跑）。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 2
LOG=scratch/tools/p6f_ruff.log
: > "$LOG"

echo "===== uv tool run --offline ruff check app tests =====" >> "$LOG"
uv tool run --offline ruff check app tests >> "$LOG" 2>&1
echo "ruff_app_tests_exit=$?"

echo "===== ruff check（本轮改动的 scratch 脚本/夹具） =====" >> "$LOG"
uv tool run --offline ruff check \
  scratch/tools/serve_unified_isolated.py \
  scratch/tools/p6e_seed_driver.py \
  scratch/tools/p6e_api_proof.py \
  scratch/unified_h_browser.py >> "$LOG" 2>&1
echo "ruff_scratch_exit=$?"

echo "===== 本轮新增/相关单测单独复跑 =====" >> "$LOG"
/home/aw/.venvs/cda/bin/python -m pytest \
  tests/unit/test_unified_run_query_v3.py \
  tests/unit/test_unified_notifications.py \
  tests/unit/test_serve_web.py -q >> "$LOG" 2>&1
echo "pytest_targeted_exit=$?"
tail -6 "$LOG"
