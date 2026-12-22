#!/usr/bin/env bash
# P10-g：先看 reclaim_containers.py 现状的 dry-run 选择面（改动前取证）。
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
PY=/home/aw/.venvs/cda/bin/python
[ -x "$PY" ] || PY=python3
echo "== python: $PY"
echo "=== dry-run（容器） ==="
"$PY" scripts/reclaim_containers.py 2>&1
echo "rc=$?"
echo "=== dry-run（容器 + 镜像 + 卷） ==="
"$PY" scripts/reclaim_containers.py --images --volumes 2>&1
echo "rc=$?"
echo "=== 遗留容器的标签/卷明细 ==="
for n in cda-v3 cda-web cda-uni-mysql-4a8056c82e51 cda-uni-minio-4a8056c82e51 cda-diag-mysql; do
    echo "--- $n"
    docker inspect "$n" --format 'State={{.State.Status}} Labels={{json .Config.Labels}} Mounts={{range .Mounts}}{{.Type}}:{{.Name}} {{end}}' 2>&1
done
