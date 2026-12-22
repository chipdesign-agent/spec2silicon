#!/usr/bin/env bash
# 单独跑两个可疑套件，判断是本轮改动引入还是跨文件顺序干扰。
set -eu
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent
npm --prefix web run test -- --run src/components/reports/AgentRepairPanel.test.tsx src/components/reports/ReportView.test.tsx 2>&1 \
  | sed 's/\x1b\[[0-9;]*m//g' | tail -25
