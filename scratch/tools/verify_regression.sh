#!/usr/bin/env bash
# 第二步：make verify（strict pytest + FIFO 真实仿真 + Phase 5.5 门禁）。
# Docker 用例显式使用 cda-eda:6.9：6.8 缺 pydantic，用它跑 docker 仿真会以
# ModuleNotFoundError 失败，那是镜像陈旧而非代码回归。
set -uo pipefail
ROOT=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
cd "$ROOT" || exit 9
export PATH="$HOME/.local/bin:$PATH"
export EDA_DOCKER_IMAGE=cda-eda:6.9
MAKE="$HOME/.local/eda/bin/make"
PY="$HOME/.venvs/cda/bin/python"
OUT=scratch/regression
mkdir -p "$OUT"

echo "image=$EDA_DOCKER_IMAGE"
"$MAKE" verify PYTHON="$PY" >"$OUT/verify.log" 2>&1
echo "verify exit=$?"
tail -25 "$OUT/verify.log"
