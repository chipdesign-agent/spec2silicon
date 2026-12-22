#!/usr/bin/env bash
# Phase 10 SVA 修正回环：只跑 slang 解析，秒级反馈。$1=设计名
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
DES=${1:?design}
docker run --rm --network=none -v "$REPO":/repo:ro cda-eda:formal \
  bash -lc "cd /tmp && yosys -Q -p 'read_slang --top $DES -D FORMAL /repo/examples/$DES/rtl/$DES.sv /repo/examples/$DES/formal/${DES}_sva.sv; prep -top $DES; stat' 2>&1 | tail -35"
