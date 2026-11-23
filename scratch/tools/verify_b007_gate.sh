#!/usr/bin/env bash
# BLOCKER-007 收口：ruff 复检 + 完整 make verify（strict → fifo → p55-gate）。
set -uo pipefail
ROOT=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
cd "$ROOT" || exit 9
export PATH="$HOME/.local/bin:$PATH"
export EDA_DOCKER_IMAGE=cda-eda:6.9
MAKE="$HOME/.local/eda/bin/make"
PY="$HOME/.venvs/cda/bin/python"
OUT=scratch/regression
mkdir -p "$OUT"

echo "== ruff"
uv tool run --offline ruff check app tests >"$OUT/b007_ruff2.log" 2>&1
echo "ruff exit=$?"
tail -3 "$OUT/b007_ruff2.log"

echo "== make verify（image=$EDA_DOCKER_IMAGE）"
"$MAKE" verify PYTHON="$PY" >"$OUT/b007_verify.log" 2>&1
echo "verify exit=$?"
tail -30 "$OUT/b007_verify.log"
