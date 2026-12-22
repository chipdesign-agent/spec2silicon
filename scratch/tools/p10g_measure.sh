#!/usr/bin/env bash
# P10-g：量化待回收对象（容器可写层 + 匿名卷真实体积），避免按表面数字外推。
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
echo "=== docker system df -v：卷明细 ==="
docker system df -v 2>/dev/null | sed -n '/^Local Volumes/,/^$/p' | head -30
echo "=== 三个遗留退出容器的卷归属 ==="
for n in cda-uni-mysql-4a8056c82e51 cda-uni-minio-4a8056c82e51 cda-diag-mysql; do
    echo "--- $n"
    docker inspect "$n" --format '{{range .Mounts}}{{.Type}} {{.Name}} dest={{.Destination}} rw={{.RW}}
{{end}}' 2>&1
done
echo "=== 悬空卷是否仍被任何容器引用 ==="
for v in 8cbabbfdcbaa0f195baf9b14682fea0c10b56137785d3c3a6603ad0314933c15 \
         1e3d3ed5f516ef379a11580f99d463409bdaddbbc1e442636e93fcff539dee5d \
         56e042c2f7bdbf5ab381f68c11f7fa9eee02e19b3019644a6fe9fd2232fe3125 \
         d569de58880c7d83dde8e1764d7d67f289a208e49544427119365b5707d4109d; do
    users=$(docker ps -a --filter volume="$v" --format '{{.Names}}' | tr '\n' ' ')
    size=$(docker volume ls -f name="$v" --format '{{.Name}}' >/dev/null && \
           docker system df -v 2>/dev/null | awk -v v="$v" '$1==v {print $3" "$4}')
    echo "$v users=[$users] size=$size"
done
echo "=== 全部悬空卷（dangling=true）及其体积 ==="
docker volume ls -f dangling=true -q | while read -r v; do
    line=$(docker system df -v 2>/dev/null | awk -v v="$v" '$1==v {print $3" "$4}')
    echo "$v $line"
done
