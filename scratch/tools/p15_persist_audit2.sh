#!/usr/bin/env bash
# 第二轮：workspaces 表结构/行数、scratch 桶与库的累计数量、遗留容器与镜像。
set -uo pipefail
name=cda-storage-mysql
pw=$(docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "$name" | sed -n 's/^MYSQL_ROOT_PASSWORD=//p' | head -1)

echo "== platform_workspaces 列名 =="
docker exec "$name" mysql -uroot -p"$pw" -N -B -e "
  SELECT CONCAT(table_schema,'.',column_name) FROM information_schema.columns
  WHERE table_name='platform_workspaces' ORDER BY table_schema, ordinal_position;" 2>&1 | grep -v 'Using a password'

echo
echo "== cda_main / cda_test 工作区行 =="
for db in cda_main cda_test; do
  echo "--- $db ---"
  docker exec "$name" mysql -uroot -p"$pw" -B "$db" -e "SELECT * FROM platform_workspaces LIMIT 10\G" 2>&1 | grep -v 'Using a password'
done

echo
echo "== 该实例全部数据库 =="
docker exec "$name" mysql -uroot -p"$pw" -N -B -e "SHOW DATABASES;" 2>/dev/null

echo
echo "== scratch 库/桶累计数量 =="
echo -n "  mysql 里 cda_unified_scratch_* 库: "
docker exec "$name" mysql -uroot -p"$pw" -N -B -e "
  SELECT COUNT(*) FROM information_schema.schemata WHERE schema_name LIKE 'cda_unified_scratch_%';" 2>/dev/null
echo -n "  minio 里 cda-unified-scratch-* 目录: "
docker exec cda-storage-minio sh -c 'ls -1 /bitnami/minio/data | grep -c "^cda-unified-scratch-"' 2>/dev/null

echo
echo "== 全部容器（含已退出）=="
docker ps -a --format '{{.Names}}\t{{.Image}}\t{{.Status}}'

echo
echo "== cda-eda 各 tag 的 IMAGE_ID（同 ID 即共享层，不重复占盘）=="
docker images --format '{{.Repository}}:{{.Tag}}\t{{.ID}}\t{{.Size}}' | grep -E 'cda-eda|cda-app'
echo -n "  镜像实际总占用: "
docker system df --format '{{.Type}}\t{{.Size}}' | sed -n '1p'
