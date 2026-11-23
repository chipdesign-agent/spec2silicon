#!/usr/bin/env bash
# BLOCKER-006 取证用：把临时容器（已补 pydantic）提交为 cda-eda:6.9，并复位镜像配置。
# 该镜像由 docker commit 派生，不是 docker/Dockerfile 的产物；
# 待 Docker Hub 可用后按仓库 Dockerfile 重建并替换。
set -euo pipefail

docker commit \
  --change 'CMD ["/bin/bash"]' \
  --change 'USER 1000:1000' \
  --change 'WORKDIR /work' \
  cda-eda-6.9 cda-eda:6.9

docker image inspect --format '{{.Id}} user={{.Config.User}} cmd={{.Config.Cmd}} wd={{.Config.WorkingDir}}' cda-eda:6.9
docker run --rm --entrypoint /opt/eda/env/bin/python cda-eda:6.9 \
  -c 'import pydantic, sys; print("pydantic", pydantic.VERSION, "python", sys.version.split()[0])'
