#!/usr/bin/env bash
# 基线提交后的验证：回滚点、内容完整性、敏感文件、以及产品文件是否被换行改写。
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
export LC_ALL=C.UTF-8

echo "===== 1. 新提交与回滚点 ====="
git log --oneline -3
echo "-- author: $(git log -1 --format='%an <%ae>')"
echo "-- parents: $(git log -1 --format='%P')"
echo "-- 回滚命令: git reset --hard HEAD^   （仅在你要求时执行）"

echo
echo "===== 2. 工作树是否干净 ====="
echo "-- status 行数: $(git status --porcelain | wc -l)"
git status --porcelain | head -5

echo
echo "===== 3. 敏感文件是否入库 ====="
echo "-- .env tracked? $(git ls-files --error-unmatch .env >/dev/null 2>&1 && echo 'YES(!!)' || echo 'no')"
echo "-- .env.example tracked? $(git ls-files --error-unmatch .env.example >/dev/null 2>&1 && echo yes || echo no)"
echo "-- runs/ artifacts/ scratch/p12-bkp 入库条数: $(git ls-files | grep -cE '^(runs|artifacts)/|p12-bkp')"
echo "-- 本次提交新增文件里的密钥字面量复扫:"
git show --name-only --format= HEAD | grep -E '\.(sh|py|ts|tsx|md)$' | while read -r f; do
  [ -f "$f" ] || continue
  grep -lE 'sk-[A-Za-z0-9]{16,}|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}' "$f" 2>/dev/null
done
echo "  （无输出即未发现令牌形态）"

echo
echo "===== 4. 三个产品文件的 blob 是否等于我刚校验过的 md5 内容 ====="
for f in app/persistence/space_store.py app/api/v3/app.py web/src/components/CapabilityNotice.tsx; do
  a=$(git show "HEAD:$f" | md5sum | cut -d' ' -f1)
  b=$(md5sum "$f" | cut -d' ' -f1)
  [ "$a" = "$b" ] && echo "  OK   $f  $a" || echo "  DIFF $f  blob=$a work=$b"
done
echo "-- 期望: 26aafc6b... / 295c8e5f... / a25a0667..."

echo
echo "===== 5. 本次提交的规模 ====="
git show --shortstat --format='' HEAD | tail -2
echo "-- 与上一提交相比未产生第二份历史: $(git log --oneline -1 --format=%h)"
