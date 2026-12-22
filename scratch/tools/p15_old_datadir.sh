#!/usr/bin/env bash
# cda-storage-mysql 的数据目录在哪、还在不在（不启动容器，只看宿主文件）。
set -uo pipefail

echo "== 挂载源 =="
docker inspect -f '{{range .Mounts}}{{println .Type "|" .Source "|" .Destination}}{{end}}' cda-storage-mysql

src=$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/var/lib/mysql"}}{{.Source}}{{end}}{{end}}' cda-storage-mysql)
echo
echo "== 数据目录大小与库目录 =="
if [ -n "$src" ] && [ -d "$src" ]; then
  du -sh "$src" 2>/dev/null
  ls -1 "$src" 2>/dev/null | grep -vE '^(#|ib|auto|binlog|ca|client|private|public|server|sys|vid|mysqld)' | head -20
else
  echo "  找不到目录：$src"
fi
