#!/usr/bin/env bash
# Phase 1.2 报告用：把本轮三个产品文件的内容级 diff 完整摊开，逐 hunk 判定归属。
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1

for f in app/persistence/space_store.py app/api/v3/app.py; do
  echo "################ $f ################"
  git diff --ignore-cr-at-eol -U2 HEAD -- "$f" | grep -vE '^(index|diff |--- |\+\+\+ )' | head -180
  echo
  echo "-- hunk 头："
  git diff --ignore-cr-at-eol HEAD -- "$f" | grep -E '^@@'
  echo "-- 总增删："
  git diff --ignore-cr-at-eol --numstat HEAD -- "$f"
  echo
done
