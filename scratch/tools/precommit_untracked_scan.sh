#!/usr/bin/env bash
# 针对未跟踪文件的定向密钥扫描 + 取证产物是否入库的判定。只读。
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
export LC_ALL=C.UTF-8

git status --porcelain | grep '^??' | sed 's/^?? //' | while read -r p; do
  if [ -d "$p" ]; then find "$p" -type f
  elif [ -f "$p" ]; then printf '%s\n' "$p"
  fi
done > /tmp/ut.list

echo "===== 1. 未跟踪文件里的赋值型密钥（已排除注释与环境变量读取）====="
total=0
while IFS= read -r f; do
  total=$((total + 1))
  hits=$(grep -nE 'API_KEY|SECRET|PASSWORD|TOKEN|ACCESS_KEY' "$f" 2>/dev/null \
    | grep -E '=' | grep -vE 'os\.environ|getenv|environ\.get|^[0-9]+: *#' | head -5)
  tok=$(grep -noE 'sk-[A-Za-z0-9]{16,}|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}' "$f" 2>/dev/null | head -3)
  if [ -n "$hits" ] || [ -n "$tok" ]; then
    echo "  !! $f"
    echo "$hits" | sed '/^$/d; s/^/       /'
    echo "$tok"  | sed '/^$/d; s/^/       TOKENISH: /'
  fi
done < /tmp/ut.list
echo "  扫描文件数: $total"

echo
echo "===== 2. 引用凭据目录/引导令牌的脚本（只列，供人工判读）====="
while IFS= read -r f; do
  grep -lqE 'secrets/|credentials|bootstrap_token|BOOTSTRAP' "$f" 2>/dev/null && echo "  ref: $f"
done < /tmp/ut.list

echo
echo "===== 3. 取证产物是否会被带进提交 ====="
for p in scratch/p12-bkp/space_store_c.py scratch/p12-infra-recheck.xml scratch/p12-f-unit.xml scratch/chrome-a1 scratch/regression; do
  ig=$(git check-ignore "$p" >/dev/null 2>&1 && echo YES || echo no)
  tk=$(git ls-files --error-unmatch "$p" >/dev/null 2>&1 && echo tracked || echo untracked)
  printf '  %-40s ignored=%-5s %s\n' "$p" "$ig" "$tk"
done
echo "-- .gitignore 中 scratch 相关行:"
grep -n 'scratch' .gitignore

echo
echo "===== 4. 历史上是否已入库过 scratch ====="
echo "  tracked under scratch/: $(git ls-files scratch | wc -l)"
git ls-files scratch | head -6
