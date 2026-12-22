#!/usr/bin/env bash
# P6-e：对真实隔离实例跑服务端 HTTP 取证（含一次性的夹具票据消费）。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 2
PY=/home/aw/.venvs/cda/bin/python
UV=/home/aw/.local/bin/uv
"$UV" tool run --offline ruff check scratch/tools/p6e_api_proof.py 2>&1 | tail -n 6
"$PY" -u scratch/tools/p6e_api_proof.py 2>&1 | tail -n 40
