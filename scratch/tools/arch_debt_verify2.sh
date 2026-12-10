#!/usr/bin/env bash
# 第二轮：决定"债务是否可删/是否活的"的关键事实。输出只用 ASCII 标签避免乱码。
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
export LC_ALL=C.UTF-8

echo "===== A. App.tsx import style ====="
grep -nE "^import|lazy" web/src/App.tsx | head -30
echo "-- count of page imports:" $(grep -cE "from ['\"]\./pages/" web/src/App.tsx)
echo "-- WorkspaceFlow page imports:" $(grep -cE "from ['\"]\./" web/src/pages/WorkspaceFlow.tsx)

echo
echo "===== B. Are v1/v2 apps actually mounted at runtime? ====="
echo "-- app/main.py:"
grep -nE "include_router|mount\(|create_.*app|FastAPI\(" app/main.py 2>/dev/null | head -20
echo "-- who imports app.api.v2:"
grep -rln "from app.api.v2\|api\.v2\.app" app scripts 2>/dev/null | grep -v __pycache__
echo "-- who imports app.api.app (v1):"
grep -rln "from app.api.app\|app\.api\.app" app scripts 2>/dev/null | grep -v __pycache__
echo "-- uvicorn entrypoints in Makefile/scripts:"
grep -rnE "uvicorn|app\.main|APP_MODULE" Makefile docker/app/*.y*ml scripts/serve_web.py 2>/dev/null | head -10

echo
echo "===== C. import_preview: async route -> sync IO? ====="
sed -n '560,600p' app/api/v3/ide_designs.py

echo
echo "===== D. failure_window schema_version conflict ====="
grep -rn "schema_version" app/ --include=*.py | grep -v __pycache__ | head -20
echo "-- CycleBench.check:"
grep -rn "class CycleBench" -A12 app/ --include=*.py 2>/dev/null | grep -v __pycache__ | head -18
echo "-- FailureRecorder / FailureWindow:"
grep -rln "class FailureWindow\|class FailureRecorder" app/ --include=*.py | grep -v __pycache__

echo
echo "===== E. draft_authority dual track ====="
grep -rn "draft_authority" app/ --include=*.py | grep -v __pycache__ | head -12
echo "-- platform_designs head_seq usage:"
grep -rn "head_seq" app/design/*.py | grep -v __pycache__ | head -8
echo "-- frontend: where draft_authority is read:"
grep -rn "draft_authority" web/src --include=*.ts --include=*.tsx | head -8

echo
echo "===== F. LEGACY_PLATFORM_MIGRATIONS vs checkpoint ====="
grep -rn "LEGACY_PLATFORM_MIGRATIONS" app/ --include=*.py | grep -v __pycache__ | head -6
