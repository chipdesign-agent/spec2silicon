#!/bin/bash
# P13 真实取证入口：Docker 隔离下跑三条用例，输出原始 JSON 行。
set -uo pipefail
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
cd "$REPO" || exit 1
export EDA_ISOLATION=docker
export EDA_DOCKER_IMAGE="${EDA_DOCKER_IMAGE:-cda-eda:6.9}"
export CHIPDESIGN_ENV_FILE=''
~/.venvs/cda/bin/python scratch/tools/p13_evidence_run.py 2>&1 | tail -40
