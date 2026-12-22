#!/usr/bin/env bash
# P6-d：全部 MySQL 分层集成（含统一报告、发布派发、迁移检查点不变量）。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 2
export EDA_DOCKER_IMAGE=cda-eda:6.9
CDA_STRICT_CI=1 CDA_STORAGE_IT=1 /home/aw/.venvs/cda/bin/python -m pytest \
  tests/integration -q -m storage_docker -p no:cacheprovider 2>&1 | tail -n 25
