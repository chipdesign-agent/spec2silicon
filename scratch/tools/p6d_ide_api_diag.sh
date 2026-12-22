#!/usr/bin/env bash
# P6-d：单独整文件重跑 ide_design_api，抓第一条 setup error 的真实原因。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 2
export EDA_DOCKER_IMAGE=cda-eda:6.9
export CDA_STRICT_CI=1 CDA_STORAGE_IT=1
/home/aw/.venvs/cda/bin/python -m pytest tests/integration/test_ide_design_api_mysql.py \
  -q -p no:cacheprovider 2>&1 | tail -n 45
