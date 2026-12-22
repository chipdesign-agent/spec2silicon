#!/usr/bin/env bash
# 持久实例现状：工作区归属、设计分布、统一链 schema 是否已在 cda_main 就位、桶清单。
# 这次启动后保持运行（用户要求全程用这两个容器持久化）。
set -uo pipefail
name=cda-storage-mysql

docker start "$name" >/dev/null || { echo "启动失败"; exit 1; }
pw=$(docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "$name" | sed -n 's/^MYSQL_ROOT_PASSWORD=//p' | head -1)
for i in $(seq 1 40); do
  docker exec "$name" mysqladmin ping -uroot -p"$pw" --silent >/dev/null 2>&1 && break
  sleep 2
done
echo "== 容器状态 =="
docker ps --filter name="$name" --format '{{.Names}} {{.Status}} {{.Ports}}'

for db in cda_main cda_test; do
  echo
  echo "===== $db：workspaces ====="
  docker exec "$name" mysql -uroot -p"$pw" -B "$db" -e "
    SELECT workspace_id, tenant_id, project_id, owner_subject, visibility, status
    FROM platform_workspaces ORDER BY created_at;" 2>/dev/null

  echo "----- $db：designs 按 scope 汇总 -----"
  docker exec "$name" mysql -uroot -p"$pw" -B "$db" -e "
    SELECT scope_key, COUNT(*) AS designs FROM platform_designs GROUP BY scope_key;" 2>/dev/null

  echo "----- $db：统一链表是否存在 -----"
  docker exec "$name" mysql -uroot -p"$pw" -N -B -e "
    SELECT GROUP_CONCAT(table_name ORDER BY table_name SEPARATOR ', ')
    FROM information_schema.tables
    WHERE table_schema='$db' AND (table_name LIKE 'platform_unified%' OR table_name LIKE 'unified%');" 2>/dev/null

  echo "----- $db：已应用的迁移标记（含 unified 关键字）-----"
  docker exec "$name" mysql -uroot -p"$pw" -N -B "$db" -e "
    SELECT migration_id FROM platform_migrations WHERE migration_id LIKE '%unified%'
    ORDER BY migration_id LIMIT 12;" 2>/dev/null
done

echo
echo "== MinIO 桶（持久实例）=="
docker exec cda-storage-minio sh -c 'ls -1 /bitnami/minio/data 2>/dev/null' | head -10
