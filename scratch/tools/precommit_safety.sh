#!/usr/bin/env bash
# 基线提交前的安全扫描：只读，不做任何写操作。
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
export LC_ALL=C.UTF-8

echo "===== 1. 仓库位置与分支 ====="
git rev-parse --abbrev-ref HEAD
git log --oneline -3
echo "-- remotes:"; git remote -v | head -4
echo "-- 是否有 upstream:"; git rev-parse --abbrev-ref --symbolic-full-name '@{u}' 2>/dev/null || echo "   none"

echo
echo "===== 2. .gitignore 是否覆盖敏感与产物目录 ====="
for p in .env runs/ artifacts/ out/ scratch/ web/node_modules/ web/dist/ .pytest_cache/ .ruff_cache/; do
  hit=$(git check-ignore -v "$p" 2>/dev/null | head -1)
  printf '  %-22s %s\n' "$p" "${hit:-NOT IGNORED}"
done

echo
echo "===== 3. 将被提交的内容里是否有敏感串（只在 diff 新增行里找）====="
echo "-- 未跟踪文件清单（前 40）："
git status --porcelain | grep '^??' | head -40
echo "-- 未跟踪文件总数: $(git status --porcelain | grep -c '^??')"

echo
echo "===== 4. 关键字扫描：即将进入 index 的密钥形态 ====="
git add -A --dry-run >/dev/null 2>&1
PAT='(API_KEY|SECRET|PASSWORD|TOKEN|ACCESS_KEY|BEGIN [A-Z]* PRIVATE KEY)'
git grep -nIE "$PAT" -- . 2>/dev/null | grep -viE 'test|\.md:|conftest|environ|getenv|os\.env' | head -20
echo "-- 命中数: $(git grep -nIE "$PAT" 2>/dev/null | wc -l)（含已有文件，需人工判读）"

echo
echo "===== 5. 大文件（>1MB）是否会入库 ====="
git status --porcelain | sed 's/^...//' | tr -d '"' | while read -r f; do
  [ -f "$f" ] || continue
  sz=$(wc -c < "$f")
  [ "$sz" -gt 1048576 ] && printf '  %8.1f MB  %s\n' "$(echo "$sz/1048576" | bc -l)" "$f"
done
echo "  (无输出即没有 >1MB 的待提交文件)"

echo
echo "===== 6. .env 本体确认 ====="
ls -la .env 2>/dev/null
git check-ignore -v .env || echo "  !!! .env NOT ignored"
