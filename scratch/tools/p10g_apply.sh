#!/usr/bin/env bash
# P10-g 执行回收：先删 3 个已退出的一次性实例，再删其释放出的匿名卷（具名卷永不入选）。
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
PY=/home/aw/.venvs/cda/bin/python
[ -x "$PY" ] || PY=python3

snap() {
    echo "--- $1"
    echo "containers_total=$(docker ps -aq | wc -l)"
    echo "containers_running=$(docker ps -q | wc -l)"
    echo "volumes_total=$(docker volume ls -q | wc -l)"
    echo "volumes_dangling=$(docker volume ls -f dangling=true -q | wc -l)"
    docker system df | sed -n '1,5p'
}

snap "BEFORE"

echo "=== STEP 1: 删除已退出容器（plain docker rm，不带 -v） ==="
"$PY" scripts/reclaim_containers.py --apply 2>&1
echo "step1_rc=$?"

echo "=== STEP 1 后：这 4 个卷应已悬空 ==="
for v in 8cbabbfdcbaa0f195baf9b14682fea0c10b56137785d3c3a6603ad0314933c15 \
         1e3d3ed5f516ef379a11580f99d463409bdaddbbc1e442636e93fcff539dee5d \
         56e042c2f7bdbf5ab381f68c11f7fa9eee02e19b3019644a6fe9fd2232fe3125 \
         d569de58880c7d83dde8e1764d7d67f289a208e49544427119365b5707d4109d; do
    echo "$v dangling_users=[$(docker ps -a --filter volume="$v" --format '{{.Names}}' | tr '\n' ' ')]"
done

echo "=== STEP 2: 匿名卷回收 dry-run（确认清单后再删） ==="
"$PY" scripts/reclaim_containers.py --volumes 2>&1 | tail -6

echo "=== STEP 3: 应用匿名卷回收 ==="
"$PY" scripts/reclaim_containers.py --volumes --apply 2>&1
echo "step3_rc=$?"

snap "AFTER"
echo "=== 剩余容器 ==="
docker ps -a --format '{{.Names}}\t{{.Image}}\t{{.Status}}' | sort
echo "=== 具名卷应全部保留 ==="
docker volume ls --format '{{.Name}}' | grep -vE '^[0-9a-f]{64}$' | sort
