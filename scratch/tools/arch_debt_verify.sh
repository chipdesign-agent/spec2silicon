#!/usr/bin/env bash
# 架构债务清单取证：逐条给出可复现的行数/引用计数，不接受文档口径。
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1

line() { printf '%-62s %s\n' "$1" "$(wc -l < "$2" 2>/dev/null || echo MISSING)"; }

echo "########## 1. 文件行数（清单里点名的）##########"
line "app/api/v3/app.py" app/api/v3/app.py
line "app/api/v3/schemas.py" app/api/v3/schemas.py
line "app/persistence/platform_db.py" app/persistence/platform_db.py
line "web/src/styles.css" web/src/styles.css
line "web/src/api/enterprise.ts" web/src/api/enterprise.ts
line "web/src/pages/DesignCanvasPage.tsx" web/src/pages/DesignCanvasPage.tsx
line "web/src/pages/WorkspaceFlow.tsx" web/src/pages/WorkspaceFlow.tsx
line "web/src/pages/DesignWorkflowPage.tsx" web/src/pages/DesignWorkflowPage.tsx
line "web/src/components/blockdiagram/ProjectExplorer.tsx" web/src/components/blockdiagram/ProjectExplorer.tsx
line "web/src/components/blockdiagram/CanvasToolbar.tsx" web/src/components/blockdiagram/CanvasToolbar.tsx
line "web/src/components/blockdiagram/WorkspaceDock.tsx" web/src/components/blockdiagram/WorkspaceDock.tsx

echo
echo "########## 2. 三代 API 是否并存 ##########"
for f in app/api/app.py app/graph/main.py app/api/v2/app.py app/workflow/v2; do
  [ -e "$f" ] && echo "  [EXISTS] $f" || echo "  [absent] $f"
done
echo "  app/api 目录: $(ls app/api | tr '\n' ' ')"
echo "  v2 app.py 是否被 v3 引用: $(grep -rn 'api.v2' app/api/v3/ 2>/dev/null | wc -l) 处"
echo "  main.py 挂载了哪些: "; grep -n 'include_router\|mount(' app/main.py 2>/dev/null | head -12

echo
echo "########## 3. ide_routing monkey-patch 实况 ##########"
grep -n 'legacy.app\|router.routes\|app.openapi\|contract_headers\|_dispatch' app/api/v3/ide_routing.py | head -20
echo "  行数: $(wc -l < app/api/v3/ide_routing.py)"

echo
echo "########## 4. CDA_IDE_CURSOR_KEY  gating 范围 ##########"
grep -n 'CDA_IDE_CURSOR_KEY\|cursor_key' app/api/v3/app.py | head -12
echo "  register_ide_design_routes 调用点: $(grep -rn 'register_ide_design_routes' app/ | wc -l)"

echo
echo "########## 5. 连接池与 async 阻塞 ##########"
grep -n 'pymysql.connect\|_pool\|ConnectionPool\|def connection\|def transaction' app/persistence/platform_db.py | head -12
echo "  import_preview 定义: "; grep -n 'def import_preview' app/api/v3/*.py
echo "  async def 路由里直接调同步 store 的其他嫌疑（count）:"
grep -rn 'async def' app/api/v3/ide_designs.py | wc -l

echo
echo "########## 6. Worker 内嵌 API 进程 ##########"
grep -n 'lifespan_context\|ThreadPoolExecutor\|BoundedProbeDispatcher\|class DebugWorker' app/api/v3/*.py app/agent/*.py 2>/dev/null | head -12

echo
echo "########## 7. unified_runs 查询参数 ##########"
grep -n 'def list_runs\|limit\|design_id\|state:' app/api/v3/unified_runs.py | grep -i 'def list_runs' -A6 | head -8
sed -n "$(grep -n 'def list_runs' app/api/v3/unified_runs.py | head -1 | cut -d: -f1),+14p" app/api/v3/unified_runs.py

echo
echo "########## 8. 前端：lazy / 缓存层 / router 版本 ##########"
echo "  App.tsx React.lazy 出现次数: $(grep -c 'React.lazy\|lazy(' web/src/App.tsx)"
echo "  App.tsx 静态 import 页面数: $(grep -c "^import .* from '\./pages/" web/src/App.tsx)"
echo "  package.json react/router/query:"
grep -E '"react"|"react-dom"|"react-router-dom"|@tanstack|swr|@xyflow|monaco-editor' web/package.json
echo "  是否存在查询缓存层: $(grep -rln 'useQuery\|QueryClientProvider\|SWRProvider' web/src | head -5)"
echo "  useAbortableLoad 调用点: $(grep -rln 'useAbortableLoad' web/src | wc -l) 个文件"

echo
echo "########## 9. blockdiagram 孤儿组件引用计数 ##########"
for c in ProjectExplorer CanvasToolbar WorkspaceDock RightRail WorkspaceTopBar AiAssistant CanvasMinimap; do
  n=$(grep -rln "from '.*blockdiagram/$c'\|from \"..*$c\"" web/src --include=*.tsx --include=*.ts | grep -v "blockdiagram/$c.tsx" | wc -l)
  echo "  $c <- 被 $n 个文件引用"
done
echo "  空目录: "; for d in web/src/components/rtl-canvas web/src/components/rtl-designer; do
  [ -d "$d" ] && echo "    [EXISTS] $d ($(ls -A "$d" | wc -l) 项)" || echo "    [absent] $d"
done

echo
echo "########## 10. i18n 覆盖实况 ##########"
for f in web/src/pages/DesignFilesPage.tsx web/src/components/TopBar.tsx web/src/components/ErrorBoundary.tsx \
         web/src/pages/RemoteProvidersPage.tsx web/src/pages/DesignOverviewPage.tsx; do
  use=$(grep -c 'useT()\|const { t' "$f" 2>/dev/null)
  printf '  %-46s useT=%s\n' "$(basename "$f")" "$use"
done
echo "  全站 useT 文件数: $(grep -rln 'useT()' web/src | wc -l) / tsx 文件总数: $(find web/src -name '*.tsx' | wc -l)"

echo
echo "########## 11. useUnsavedGuard 实现方式 ##########"
grep -n 'useBlocker\|addEventListener\|beforeunload\|capture' web/src/hooks/useUnsavedGuard.ts | head -10

echo
echo "########## 12. FRONTEND_ARCHITECTURE_AUDIT.md 的自述口径 ##########"
grep -n 'React 19\|react@19\|2,000\|~2000\|useBlocker\|暗色\|ErrorBoundary\|styles.css' FRONTEND_ARCHITECTURE_AUDIT.md | head -12
echo "  该文档行数: $(wc -l < FRONTEND_ARCHITECTURE_AUDIT.md)"
