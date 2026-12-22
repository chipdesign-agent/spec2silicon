#!/usr/bin/env bash
# P6-d：环境缺失导致的 fail-closed 用例，补上 EDA_DOCKER_IMAGE 后定向重跑。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 2
export EDA_DOCKER_IMAGE=cda-eda:6.9
export EDA_REQUIRE_DOCKER=1
CDA_STRICT_CI=1 /home/aw/.venvs/cda/bin/python -m pytest \
  tests/integration/test_coverage_real.py::test_docker_coverage_readonly_mounts \
  tests/integration/test_fifo_simulation.py::test_host_and_docker_runs_isolate_workspaces \
  -q -p no:cacheprovider 2>&1 | tail -n 20
