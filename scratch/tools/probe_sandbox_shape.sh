#!/usr/bin/env bash
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1

echo '=== U1. app/k8s 目录与公开符号 ==='
find app/k8s -name '*.py' | sort
grep -nE '^(class|def) ' app/k8s/*.py | head -30

echo
echo '=== U2. k8s 的 import（是否只依赖 runtime_adapter/observability） ==='
grep -n '^from app\.\|^import app\.' app/k8s/*.py

echo
echo '=== U3. HostSandboxController 方法面（现役、活的） ==='
grep -nE '    def |^class ' app/sandbox/controller.py | head -40

echo
echo '=== U4. RuntimeAdapter Protocol 方法面 ==='
grep -nE '    def |^class |^@' app/sandbox/runtime_adapter.py | head -40

echo
echo '=== U5. execution_infra_store 的类与公开方法 ==='
grep -nE '^(class|def) |    def ' app/persistence/execution_infra_store.py | head -40

echo
echo '=== U6. execution_infra_schema 建了哪些表 ==='
grep -nE 'CREATE TABLE|TABLE_NAME|^[A-Z_]+ =' app/persistence/execution_infra_schema.py | head -20
