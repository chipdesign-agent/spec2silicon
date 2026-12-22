#!/usr/bin/env bash
# Phase 2 Stage A：Lease 命名审计（对齐用户目标词汇 ResourceLease/AttemptFencing/WorkerRegistration）
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1

echo '=== C1. 所有含 Lease 的 class / def 定义（app/ 内） ==='
grep -rn --include='*.py' -E '^(class|def) [A-Za-z_]*[Ll]ease' app | sed 's/:\s*$//'

echo
echo '=== C2. 所有含 lease 的表名 ==='
grep -rn --include='*.py' -oE 'platform_[a-z_]*lease[a-z_]*' app | sort -u -t: -k3 | awk -F: '{print $3" <- "$1":"$2}' | sort -u

echo
echo '=== C3. AttemptFencing 语义的实现载体（谁写 fencing_token） ==='
grep -rln --include='*.py' 'fencing_token' app

echo
echo '=== C4. WorkerLeaseStore / ResourceLeaseStore / SchedulerLeaseStore 使用方 ==='
for c in WorkerLeaseStore ResourceLeaseStore SchedulerLeaseStore SandboxLeaseStore MySQLSandboxLeaseStore ExecutionLease WorkerRegistration LeaseRecord; do
  echo "--- $c ---"
  grep -rn --include='*.py' "\b$c\b" app scripts | head -8
done

echo
echo '=== C5. 命名冲突：同一概念多个名字 / 同名不同概念 ==='
grep -rn --include='*.py' -E 'class .*(Lease|Fence|Fencin)' app | head -20
echo '--- file_lease / 进程锁语义 ---'
grep -rn --include='*.py' -E 'file_lease|FileLock|_lock_path' app | head -10
