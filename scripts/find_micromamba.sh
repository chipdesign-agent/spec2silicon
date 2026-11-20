#!/usr/bin/env bash
# 在 USTC conda-forge 镜像的 linux-64 目录列表中查找 micromamba 包（只读操作）
set -uo pipefail
BASE="https://mirrors.ustc.edu.cn/anaconda/cloud/conda-forge/linux-64/"

echo "== HTTP head =="
curl -sS -o /dev/null -w 'status=%{http_code} bytes=%{size_download}\n' --max-time 60 "$BASE"

echo "== micromamba 包（最多 10 条）=="
curl -sS --max-time 240 "$BASE" \
    | grep -o 'micromamba-[0-9][0-9.]*-[0-9]*\.tar\.bz2' \
    | sort -u | tail -10
