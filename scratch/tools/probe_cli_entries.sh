#!/usr/bin/env bash
# Phase 2 Stage A 取证：找出静态导入图看不见的运行期入口
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1

echo '=== A1. app/ scripts/ 源码里拼出来的 python -m 子进程 ==='
grep -rn --include='*.py' -e '"-m"' -e "'-m'" -e '--module' app scripts | head -40

echo
echo '=== A2. "-m" 附近的模块名参数（上一行的字面量） ==='
grep -rn --include='*.py' -B2 -e '"-m"' app scripts | grep -E '"app\.|'"'"'app\.' | head -40

echo
echo '=== A3. Makefile / mk / docker 里的 -m app. ==='
grep -rn -e '-m app\.' Makefile examples docker 2>/dev/null | head -30

echo
echo '=== A4. job_simulation / job_verdict 全部引用 ==='
grep -rn 'job_simulation' --include='*.py' --include='*.mk' --include='Makefile' --include='*.yml' --include='*.md' app scripts examples docker Makefile docs 2>/dev/null | head -30
echo '--- job_verdict ---'
grep -rn 'job_verdict' --include='*.py' --include='*.mk' --include='Makefile' --include='*.yml' app scripts examples docker Makefile 2>/dev/null | head -30

echo
echo '=== A5. 容器/镜像内执行的命令（ENTRYPOINT/CMD/docker exec） ==='
grep -rn -e 'ENTRYPOINT' -e 'CMD ' -e 'docker exec' -e 'docker compose exec' docker examples 2>/dev/null | head -20

echo
echo '=== A6. profile / 装配注册表（动态选择实现的地方） ==='
grep -rn --include='*.py' -e 'import_string' -e 'load_entry_point' -e 'pkg_resources' -e 'entry_points' app scripts pyproject.toml 2>/dev/null | head -20
grep -rn -e '\[project.scripts\]' -A10 pyproject.toml 2>/dev/null | head -20
