#!/usr/bin/env bash
# P6-d：真实 MySQL/MinIO 存储集成（make test-mysql 的等价命令，WSL 无 make）。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 2
export EDA_DOCKER_IMAGE=cda-eda:6.9
CDA_STRICT_CI=1 CDA_STORAGE_IT=1 /home/aw/.venvs/cda/bin/python -m pytest \
  tests/integration/test_storage_docker.py \
  tests/integration/test_run_store_mysql.py \
  tests/integration/test_storage_isolation.py \
  tests/integration/test_orfs_run_store_mysql.py \
  -q -p no:cacheprovider 2>&1 | tail -n 20
