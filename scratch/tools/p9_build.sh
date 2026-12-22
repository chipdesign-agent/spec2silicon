#!/usr/bin/env bash
# 构建 Phase 9 形式镜像并把完整输出留证。
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
mkdir -p out
docker build -f docker/Dockerfile.formal -t cda-eda:formal scratch/p9_image > out/p9_build.log 2>&1
echo "build_exit=$?" >> out/p9_build.log
tail -20 out/p9_build.log
