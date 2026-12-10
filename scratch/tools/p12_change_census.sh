#!/usr/bin/env bash
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
echo "=== web/src 变更状态计数 ==="
git status --porcelain -- web/src | awk '{print $1}' | sort | uniq -c
echo
echo "=== 非 modified（即新增/未跟踪）条目 ==="
git status --porcelain -- web/src | grep -v '^ M ' | head -20
echo
echo "=== 本轮 Phase 1.2 实际触及的文件（对照我的操作记录）==="
for f in web/src/components/CapabilityNotice.tsx \
         web/src/components/CapabilityNotice.test.tsx \
         web/src/components/enterprise/SpaceGovernance.test.tsx \
         web/src/components/enterprise/SimulatorProfileManager.test.tsx \
         web/src/hooks/useEnterpriseSessionIsolation.test.tsx \
         web/src/pages/DesignTasksPage.test.tsx \
         web/src/pages/DesignWorkflowPage.test.tsx \
         web/src/pages/SettingsPages.test.tsx \
         web/src/pages/WorkspaceFlow.test.tsx; do
  printf '%-58s %s\n' "$f" "$(git status --porcelain -- "$f" | cut -c1-2 | tr -d ' ')"
done
echo
echo "=== 后端本轮触及文件 ==="
for f in app/persistence/space_store.py app/api/v3/app.py \
         tests/integration/test_workspace_discovery_mysql.py \
         tests/integration/test_workspace_visibility_idempotency_mysql.py \
         tests/integration/test_space_projection_consistency_mysql.py; do
  printf '%-64s %s\n' "$f" "$(git status --porcelain -- "$f" | cut -c1-2 | tr -d ' ')"
done
