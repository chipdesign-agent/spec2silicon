#!/usr/bin/env bash
# Phase 10 §10.4-3：逐设计跑覆盖率取证。$1=用例集(visible|hidden)，其余为设计名。
SET=${1:?visible|hidden}
shift
for d in "$@"; do
  echo "##### $d / $SET #####"
  bash /mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scratch/tools/p10_covrun.sh "$d" 1 "$SET"
done
