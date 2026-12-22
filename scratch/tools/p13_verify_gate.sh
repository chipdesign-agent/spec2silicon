#!/bin/bash
# P13 红线门禁：fifo-verify（golden 真仿真）+ p55-gate（红线 4 基线 + replay 基准）。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
export CHIPDESIGN_ENV_FILE=''
~/.venvs/cda/bin/python scripts/verify.py --only fifo-verify --only p55-gate
echo "verify_exit=$?"
