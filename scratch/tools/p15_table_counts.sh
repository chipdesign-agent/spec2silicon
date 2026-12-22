#!/usr/bin/env bash
# cda_main 到底有多少平台表（核对"缺 platform_designs"这条旧结论是否还成立）。
set -uo pipefail
pw=$(docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' cda-storage-mysql \
     | sed -n 's/^MYSQL_ROOT_PASSWORD=//p' | head -1)

echo "== 每个库的 platform_* 表数量 =="
docker exec cda-storage-mysql mysql -uroot -p"$pw" -B -e "
  SELECT table_schema, COUNT(*) AS platform_tables,
         SUM(table_name='platform_designs') AS has_designs,
         SUM(table_name LIKE 'platform_unified%') AS unified_tables
  FROM information_schema.tables
  WHERE table_name LIKE 'platform%' AND table_schema LIKE 'cda%'
  GROUP BY table_schema;" 2>/dev/null

echo
echo "== cda_main 是否有统一链运行记录 =="
docker exec cda-storage-mysql mysql -uroot -p"$pw" -B cda_main -e "
  SELECT 'platform_runs' t, COUNT(*) n FROM platform_runs
  UNION ALL SELECT 'platform_unified_runs', COUNT(*) FROM platform_unified_runs
  UNION ALL SELECT 'platform_unified_tool_executions', COUNT(*) FROM platform_unified_tool_executions;" 2>/dev/null
