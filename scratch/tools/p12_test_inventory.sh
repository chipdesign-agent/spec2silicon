#!/usr/bin/env bash
# Phase 1.2 报告用：列出本轮新增/扩展测试文件的用例名与计数。
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1

for f in tests/integration/test_workspace_discovery_mysql.py \
         tests/integration/test_workspace_visibility_idempotency_mysql.py \
         tests/integration/test_space_projection_consistency_mysql.py; do
  n=$(grep -c '^def test_' "$f")
  echo "### $f  ($n tests)"
  grep -o '^def test_[a-z0-9_]*' "$f" | sed 's/^def /  - /'
  echo
done

echo "### 前端新增/扩展用例"
for f in web/src/components/CapabilityNotice.test.tsx \
         web/src/components/enterprise/SpaceGovernance.test.tsx \
         web/src/hooks/useEnterpriseSessionIsolation.test.tsx; do
  n=$(grep -cE '^\s*it\(' "$f")
  echo "--- $f ($n it)"
  grep -oE "^\s*it\('[^']*'" "$f" | sed "s/^\s*it('//; s/'$//" | sed 's/^/  - /'
  echo
done
