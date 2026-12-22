#!/usr/bin/env bash
# P6-f 记账前的最后一次事实核对：本轮工作树里与 P6 相关的真实改动面。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 2
echo "== HEAD =="
git log --oneline -1
echo
echo "== 新增未跟踪（P6 相关）=="
for f in app/api/v3/unified_notifications.py tests/unit/test_unified_notifications.py \
         tests/unit/test_unified_run_query_v3.py web/src/components/activity/NotificationFeed.tsx \
         web/src/components/reports/ServerEvidence.tsx; do
  printf '%-56s %s 行\n' "$f" "$(wc -l < "$f" 2>/dev/null || echo '缺失')"
done
echo
echo "== P6 相关已改文件的 diff 规模 =="
git diff --stat -- app/api/v3/unified_runs.py app/api/v3/app.py app/events/store.py \
  app/workflow/unified/runs.py web/src/api/workspace.ts web/src/components/design/DesignRunsPanel.tsx \
  web/src/components/reports/ReportView.tsx web/src/components/reports/RunActivity.tsx \
  web/src/pages/WorkspaceFlow.tsx web/src/pages/DesignRunsPage.tsx web/src/styles.css \
  scripts/serve_web.py tests/unit/test_serve_web.py | tail -14
echo
echo "== 前端是否还残留本地过滤冒充全量的说明文案 =="
grep -rn "not a complete historical index\|apply only to loaded" web/src | head -5 || echo "（已无）"
echo
echo "== 通知路由与 kinds 白名单 =="
grep -n "router = APIRouter\|@router.get\|NOTIFICATION" app/api/v3/unified_notifications.py | head -12
