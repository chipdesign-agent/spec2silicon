#!/bin/sh
# C-6 挂载范围：只应看到仓库根（及只读加固时的 sim_build / out 子挂载），宿主其他目录不可见。
REPO="$1"
entries() { ls -A "$1" 2>/dev/null | wc -l | tr -d ' '; }

echo "--- repo mounts（mountpoint|fstype|options）---"
awk -v p="$REPO" '$2==p || index($2, p"/")==1 { print $2"|"$3"|"$4 }' /proc/self/mounts
echo "--- visibility ---"
echo "REPO_ENTRIES=$(entries "$REPO")"
echo "PARENT_LIST=$(ls -A "$REPO/.." 2>/dev/null | tr '\n' ' ')"
echo "HOST_HOME_LIST=$(ls -A /mnt/c/Users/aw 2>/dev/null | tr '\n' ' ')"
echo "HOST_PROJECTS_LIST=$(ls -A /mnt/c/Users/aw/IdeaProjects 2>/dev/null | tr '\n' ' ')"
echo "SSH_DIR=$([ -e /home/aw/.ssh ] && echo present || echo absent)"
echo "HOST_GITCONFIG=$([ -e /mnt/c/Users/aw/.gitconfig ] && echo present || echo absent)"
