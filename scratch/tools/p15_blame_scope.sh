#!/usr/bin/env bash
# 判定 4 个红测是否与本次改动同链路：是否引用 DesignShell / SidebarNav / workspaceLink。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent/web/src || exit 2

for f in pages/WaveformPage.tsx pages/WorkspaceFlow.tsx components/reports/ReportView.tsx \
         components/reports/AgentRepairPanel.tsx; do
  echo "--- $f"
  grep -nE 'DesignShell|SidebarNav|workspaceLink|forgetDesign' "$f" | head -4
done

echo
echo "== 这 4 个测试文件是否被我今天的改动间接影响（看 git 修改时间）=="
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 2
for f in web/src/pages/WaveformPage.tsx web/src/components/reports/ReportView.tsx \
         web/src/components/reports/AgentRepairPanel.tsx web/src/pages/WaveformPage.test.tsx; do
  printf "%-58s %s\n" "$f" "$(stat -c '%y' "$f" 2>/dev/null | cut -c1-19)"
done
