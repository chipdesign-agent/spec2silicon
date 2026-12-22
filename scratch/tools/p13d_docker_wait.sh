#!/bin/bash
# 等待 Docker Desktop 引擎就绪（不启动容器，仅探测），随后输出 EDA 镜像清单。
for i in $(seq 1 40); do
  if timeout 10 docker info >/dev/null 2>&1; then
    echo "DOCKER_READY polls=$i"
    timeout 30 docker images --format '{{.Repository}}:{{.Tag}} {{.Size}}' | grep -E 'cda-eda|openroad|orfs|eda' | head -20
    timeout 30 docker ps -a --format '{{.Names}} | {{.Image}} | {{.Status}}' | head -30
    exit 0
  fi
  sleep 5
done
echo "DOCKER_STILL_DOWN"
exit 1
