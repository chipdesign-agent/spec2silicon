#!/usr/bin/env bash
# 证据：旧存储栈的 MySQL（当前 Exited）里到底有几条设计/版本，用完即停回原状态。
set -uo pipefail
name=cda-storage-mysql

docker start "$name" >/dev/null || { echo "启动失败"; exit 1; }
trap 'docker stop "$name" >/dev/null && echo "[已停止 $name，回到原状态]"' EXIT

for i in $(seq 1 30); do
  docker exec "$name" mysqladmin ping -uroot -p"$(docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' $name | sed -n 's/^MYSQL_ROOT_PASSWORD=//p' | head -1)" --silent >/dev/null 2>&1 && break
  sleep 2
done

pw=$(docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "$name" | sed -n 's/^MYSQL_ROOT_PASSWORD=//p' | head -1)

echo "== 旧实例各库行数 =="
for db in cda_main cda_scratch cda_test cda_unified_scratch_3e0247b7f9e2; do
  out=$(docker exec "$name" mysql -uroot -p"$pw" -N -B -e "
    SELECT CONCAT(
      IFNULL((SELECT COUNT(*) FROM \`$db\`.platform_designs),'-'), ' designs / ',
      IFNULL((SELECT COUNT(*) FROM \`$db\`.platform_unified_revisions),'-'), ' unified-rev / ',
      IFNULL((SELECT COUNT(*) FROM \`$db\`.platform_design_revisions),'-'), ' legacy-rev');" 2>/dev/null)
  echo "  $db -> ${out:-<无表或无库>}"
done

echo
echo "== cda_main 的设计清单（前 20 条）=="
docker exec "$name" mysql -uroot -p"$pw" -B cda_main -e "
  SELECT design_id, scope_key, design_key, display_name, created_at
  FROM platform_designs ORDER BY created_at DESC LIMIT 20;" 2>/dev/null

echo
echo "== cda_unified_scratch_3e0247b7f9e2 的设计清单（前 20 条）=="
docker exec "$name" mysql -uroot -p"$pw" -B cda_unified_scratch_3e0247b7f9e2 -e "
  SELECT design_id, scope_key, design_key, display_name, created_at
  FROM platform_designs ORDER BY created_at DESC LIMIT 20;" 2>/dev/null
