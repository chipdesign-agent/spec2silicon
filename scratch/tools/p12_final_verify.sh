#!/usr/bin/env bash
# Phase 1.2 收尾：三产品文件 md5 + 新增文件存在性 + PROGRESS 追加结果复核。
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1

echo "=== 产品/源码文件 md5（期望值见注释）==="
md5sum app/persistence/space_store.py \
       app/api/v3/app.py \
       web/src/components/CapabilityNotice.tsx
echo "  expect space_store=26aafc6ba4185b0b1264aa6b2af0c223"
echo "  expect app.py     =295c8e5faa0258520b3387c608b0e3bc"
echo "  expect notice     =a25a06671a91f050d688e0b57d40bfbb"
echo
echo "=== 与备份逐字节比对 ==="
diff -q scratch/p12-bkp/space_store_c.py app/persistence/space_store.py && echo "  space_store OK"
diff -q scratch/p12-bkp/app.py app/api/v3/app.py && echo "  app.py OK"
diff -q scratch/p12-bkp/CapabilityNotice.new.tsx web/src/components/CapabilityNotice.tsx && echo "  notice OK"
echo
echo "=== 关键改动行仍存在 ==="
grep -n "OR w.visibility = %s" app/persistence/space_store.py
grep -n "FOR UPDATE" app/persistence/space_store.py
grep -n "level is ResourceLevel.WORKSPACE" app/api/v3/app.py
grep -n "is not enabled" web/src/components/CapabilityNotice.tsx | head -2
echo
echo "=== 临时残留检查 ==="
ls web/scratch-typecheck.txt 2>/dev/null && echo "  !! 残留" || echo "  web/scratch-typecheck.txt 已清除"
echo
echo "=== PROGRESS.md ==="
wc -l PROGRESS.md
grep -c $'\r' PROGRESS.md
grep -n '^## Workspace 一致性 Phase 1.2' PROGRESS.md
