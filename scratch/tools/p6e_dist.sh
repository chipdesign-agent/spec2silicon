#!/usr/bin/env bash
# 只读：看真实库里 Run 的设计分布与提案状态，用来判断浏览器里"设计过滤后仍是 56"是否为真。
set -uo pipefail
C=cda-uni-mysql-1d68637d0302
DB=cda_unified_scratch_1d68637d0302
PW=$(docker inspect --type container --format '{{range .Config.Env}}{{println .}}{{end}}' "$C" \
    | sed -n 's/^MYSQL_ROOT_PASSWORD=//p')
Q1="SELECT design_id, COUNT(*) AS runs FROM ${DB}.platform_unified_runs GROUP BY design_id ORDER BY runs DESC;"
Q2="SELECT d.name, d.design_id, (SELECT COUNT(*) FROM ${DB}.platform_unified_runs r WHERE r.design_id=d.design_id) AS runs FROM ${DB}.platform_designs d;"
Q3="SELECT state, COUNT(*) AS n FROM ${DB}.platform_patch_proposals GROUP BY state;"
docker exec -e MYSQL_PWD="$PW" "$C" mysql -N -B -e "$Q1" 2>&1 | head -10
echo "--- designs ---"
docker exec -e MYSQL_PWD="$PW" "$C" mysql -N -B -e "$Q2" 2>&1 | head -10
echo "--- proposals ---"
docker exec -e MYSQL_PWD="$PW" "$C" mysql -N -B -e "$Q3" 2>&1 | head -10
