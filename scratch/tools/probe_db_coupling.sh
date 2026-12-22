#!/usr/bin/env bash
# Phase 2 Stage A：死码集群 vs 数据库语义的耦合度（决定能否在不改 DB 语义的前提下删）
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1

echo '=== D1. execution_infra_schema / execution_schema 谁引用 ==='
for m in execution_infra_schema execution_schema; do
  echo "--- app.persistence.$m ---"
  grep -rn --include='*.py' "from app.persistence.$m\|app\.persistence\.$m\|from \.$m" app scripts tests | head -12
done

echo
echo '=== D2. 迁移链注册表（哪些 schema 进了 active profile） ==='
grep -rn --include='*.py' -E 'MIGRATIONS|Migration\(|register|PROFILE|profiles' app/persistence/migrate.py | head -25
echo '--- migrate.py import 了哪些 schema 模块 ---'
grep -n 'import' app/persistence/migrate.py | head -25

echo
echo '=== D3. platform_sandbox_leases / platform_execution_leases 是否在活表清单里 ==='
grep -rn 'platform_sandbox_leases\|platform_execution_leases' app | head -20

echo
echo '=== D4. unified_backup 的活表清单（含 attempt_leases） ==='
grep -n 'platform_.*lease' app/persistence/unified_backup.py | head -12
