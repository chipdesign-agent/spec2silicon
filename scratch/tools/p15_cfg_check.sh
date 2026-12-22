#!/usr/bin/env bash
# 三个 profile 到底连的是不是同一台 MySQL 实例；EDA 镜像在哪里配置；Docker 实际占用。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 2

echo "== .env 里的 host/port/database（不打印口令）=="
grep -E '^CDA_MYSQL_(MAIN|TEST|SCRATCH)_(HOST|PORT|DATABASE)=' .env
echo "  CDA_MYSQL_PROFILE=$(sed -n 's/^CDA_MYSQL_PROFILE=//p' .env)"
echo "  CDA_MINIO_ENDPOINT=$(sed -n 's/^CDA_MINIO_ENDPOINT=//p' .env)"
grep -E '^CDA_MINIO_(MAIN|TEST|SCRATCH)_BUCKET=' .env

echo
echo "== EDA_DOCKER_IMAGE / 执行镜像出现在哪些配置文件 =="
grep -rIn --exclude-dir=node_modules --exclude-dir=.venv --exclude-dir=scratch \
  --exclude-dir=.git --exclude-dir=artifacts --exclude-dir=runs --exclude-dir=out \
  -e 'EDA_DOCKER_IMAGE' -e 'image_reference' -e 'cda-eda:' . 2>/dev/null \
  | grep -vE '^\./docs/|\.md:' | head -20

echo
echo "== Docker 磁盘占用总览 =="
docker system df
