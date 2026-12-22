#!/usr/bin/env bash
# 对比两棵树的依赖闭包快照：验证本次改动是否漂移 verification_digest
set -u

run_in() {
  local tree="$1" label="$2"
  echo "===== $label : $tree ====="
  ( cd "$tree" && /home/aw/.venvs/cda/bin/python - <<'PY'
import sys, hashlib
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
from app.workflow.v2.dependencies import _snapshot_files
from app.verification.registry import get_design_profile, supported_designs

root = Path.cwd()
names = list(supported_designs())
print("design 数:", len(names))
edited = ("app/agent/prompts/__init__.py", "app/agent/input_view.py", "app/errors.py")
for name in names:
    try:
        p = get_design_profile(name, root=root)
        files = _snapshot_files(p, root)
    except Exception as exc:
        print(f"  [skip] {name}: {type(exc).__name__}: {str(exc)[:70]}")
        continue
    blob = "|".join(f"{f.path}:{f.checksum}" for f in files)
    digest = hashlib.sha256(blob.encode()).hexdigest()[:16]
    paths = {f.path for f in files}
    touched = [e for e in edited if e in paths]
    print(f"  {name:22s} files={len(files):4d} digest={digest} 含被改文件={touched or '无'}")
PY
  )
  echo
}

run_in /mnt/c/Users/aw/IdeaProjects/chipdesign-agent "工作树（含 G1 接线）"
run_in /mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scratch/baseline-head-g1 "基线 HEAD（纯净）"
