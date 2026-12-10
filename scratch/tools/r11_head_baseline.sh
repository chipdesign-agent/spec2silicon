#!/usr/bin/env bash
# Phase 1.1 HEAD 基线对照（一次性、自恢复）：
#   1) 用 git show HEAD:<path> 临时替换本轮改过的 5 个文件（备份已核对 md5 一致）
#   2) 跑当前失败的单元/集成文件，落 junitxml
#   3) 无论从哪一步退出，trap 都把 5 个文件按备份还原
# 不用 git stash/checkout：Windows git.exe 写操作被沙箱拒绝，WSL git 因
# core.autocrlf 差异会把几百个换行符噪声文件判为已修改，整体回退会误伤。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent
export CDA_STORAGE_IT=1
export PATH="$HOME/.local/eda/bin:$HOME/.local/bin:$PATH"
export CHIPDESIGN_EDA_PREFIX="$HOME/.local/eda"
PY=/home/aw/.venvs/cda/bin/python
SWITCH=scratch/tools/r11_tree_switch.sh
DONE=0

finish() {
  if [ "$DONE" = "0" ]; then
    echo "!! restoring working tree from scratch/r11-backup/"
    bash "$SWITCH" restore
    DONE=1
  fi
}
trap finish EXIT INT TERM

echo "=== switch to HEAD $(date -u +%FT%TZ)"
bash "$SWITCH" revert || { echo "!! revert failed"; exit 1; }
echo "=== HEAD app/security/identity.py has role_bound_at: "
grep -c 'role_bound_at' app/security/identity.py || true

mapfile -t UNIT < <(tr -d '\r' < scratch/r11-base-unit.txt | grep -v '^[[:space:]]*$')
mapfile -t IT < <(tr -d '\r' < scratch/r11-base-it.txt | grep -v '^[[:space:]]*$')

echo "=== baseline unit start $(date -u +%FT%TZ)"
"$PY" -m pytest "${UNIT[@]}" -q -p no:cacheprovider \
  --junitxml=scratch/r11-head-baseline-unit.xml 2>&1 | tail -10

echo "=== baseline it start $(date -u +%FT%TZ)"
"$PY" -m pytest "${IT[@]}" -q -m storage_docker -p no:cacheprovider \
  --junitxml=scratch/r11-head-baseline-it.xml 2>&1 | tail -10
echo "=== baseline it end $(date -u +%FT%TZ)"

echo "=== switch back $(date -u +%FT%TZ)"
bash "$SWITCH" restore || { echo "!! RESTORE FAILED"; exit 1; }
DONE=1
echo "=== finished $(date -u +%FT%TZ)"
