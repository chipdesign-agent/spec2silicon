#!/usr/bin/env bash
# 4 处代码改动（whitelist.py / build.py / simulation.mk / Dockerfile）的回归验证。
# 第一步：静态检查 + 单元测试。第二步（另脚本）是 make verify。
set -uo pipefail
ROOT=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
cd "$ROOT" || exit 9
export PATH="$HOME/.local/bin:$PATH"
MAKE="$HOME/.local/eda/bin/make"
PY="$HOME/.venvs/cda/bin/python"
OUT=scratch/regression
mkdir -p "$OUT"

echo "== make lint"
"$MAKE" lint >"$OUT/lint.log" 2>&1
echo "lint exit=$?"
tail -3 "$OUT/lint.log"

echo "== make test (tests/unit)"
"$MAKE" test PYTHON="$PY" >"$OUT/unit.log" 2>&1
echo "unit exit=$?"
tail -5 "$OUT/unit.log"
