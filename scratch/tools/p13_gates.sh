#!/bin/bash
# P13 全量门禁：pytest tests/unit + ruff check app tests。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
echo "===== pytest tests/unit ====="
~/.venvs/cda/bin/python -m pytest tests/unit -q 2>&1 | tail -15
echo "===== ruff check app tests ====="
/home/aw/.local/bin/uv tool run --offline ruff check app tests 2>&1 | tail -10
