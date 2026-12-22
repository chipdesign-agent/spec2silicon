#!/usr/bin/env bash
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1

echo '=== V1. ExecutionEnvironment 定义在哪、谁在用（是否活） ==='
grep -rn --include='*.py' 'class ExecutionEnvironment' app
echo '--- 导入方 ---'
grep -rn --include='*.py' 'ExecutionEnvironment' app scripts | grep -v 'execution_infra_store\|execution_environment.py:' | head -20

echo
echo '=== V2. execution_environment.py 是否可达（v3 审计里它不在岛内？） ==='
grep -n 'execution_environment\|execution_infra_store' scratch/tools/phase2a_islands_v3.md

echo
echo '=== V3. DockerRuntimeAdapter 的使用方 ==='
grep -rn --include='*.py' 'DockerRuntimeAdapter\|RuntimeAdapter' app scripts tests | head -20

echo
echo '=== V4. runtime_type 取值（两代适配器） ==='
grep -rn --include='*.py' 'runtime_type' app | head -12

echo
echo '=== V5. ContainerSpec vs RuntimeContainerSpec 是否重复 ==='
grep -n 'class ContainerSpec\|class RuntimeContainerSpec\|class MountSpec\|class RuntimeMountSpec' app/sandbox/models.py app/sandbox/runtime_adapter.py

echo
echo '=== V6. v3 API 是否已有 execution infra 路由 ==='
grep -rn --include='*.py' 'EnvironmentStore\|InstanceStore\|MySQLSandboxLeaseStore' app | head
grep -rn 'register_.*_routes' app/api/v3/app.py | head -20
