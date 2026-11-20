"""暂存突变体工程的 Makefile 必须是可重定位的。

E1 基线踩过的坑：`_stage_mutant` 一开始把 `ROOT := /mnt/c/...` 的 **realpath**
（WSL 里是 `/mnt/wsl/docker-desktop-bind-mounts/<distro>/...`）写进 Makefile。
Docker Desktop 重启后 distro ID 变了，`include` 找不到 `examples/common.mk`，
`make` 0.01s 就退出 → 整批 mutants 样本被记成 `tool_error`（10/10），
看起来像"模型修不好"，其实是环境被写死的路径打断。
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DATASETS_PY = ROOT / "bench" / "e1" / "datasets.py"


def _load_datasets():
    spec = importlib.util.spec_from_file_location("e1_datasets_under_test", DATASETS_PY)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _fake_layout(tmp_path: Path) -> tuple[Path, Path, Path]:
    """造一个最小仓库布局：examples/counter + out/e1/staged。"""
    repo = tmp_path / "repo"
    design_dir = repo / "examples" / "counter"
    (design_dir / "verification").mkdir(parents=True)
    (design_dir / "verification_hidden").mkdir(parents=True)
    for name, text in (
        ("verification/counter_test.py", "# visible\n"),
        ("verification_hidden/counter_hidden_test.py", "# hidden\n"),
        ("spec.yaml", "design: counter\n"),
    ):
        (design_dir / name).write_text(text, encoding="utf-8")
    mutant = repo / "bench" / "mutants" / "counter__x.sv"
    mutant.parent.mkdir(parents=True)
    mutant.write_text("module counter(); endmodule\n", encoding="utf-8")
    return repo, design_dir, mutant


def test_staged_makefile_has_no_absolute_path(tmp_path: Path, monkeypatch):
    module = _load_datasets()
    repo, _design_dir, mutant = _fake_layout(tmp_path)
    monkeypatch.setattr(module, "REPO_ROOT", repo)
    monkeypatch.setattr(module, "EXAMPLES", repo / "examples")
    monkeypatch.setattr(module, "STAGED_ROOT", repo / "out" / "e1" / "staged")
    monkeypatch.setattr(module, "_design_tests", lambda design: (7, 5))

    target = module._stage_mutant(
        design="counter", sample_id="counter__x", rtl_source=mutant, seed=20261112
    )
    text = (target / "Makefile").read_text(encoding="utf-8")
    # 只看生效行（注释里会提到这个坑，允许出现 /mnt/ 字样）
    body = "\n".join(
        line for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")
    )

    # 不写死任何仓库绝对路径（尤其不能出现 /mnt/... 或 tmp 路径）
    assert str(repo) not in body
    assert "/mnt/" not in body
    assert "ROOT := $(patsubst %/,%,$(dir $(abspath $(lastword $(MAKEFILE_LIST)))))" in body
    # 相对深度：out/e1/staged/<design>/<sample> → 仓库根 5 层
    assert "REPO_ROOT := $(abspath $(ROOT)/../../../../..)" in body
    assert "include $(REPO_ROOT)/examples/common.mk" in body


def test_stale_makefile_is_rewritten(tmp_path: Path, monkeypatch):
    module = _load_datasets()
    repo, _design_dir, mutant = _fake_layout(tmp_path)
    monkeypatch.setattr(module, "REPO_ROOT", repo)
    monkeypatch.setattr(module, "EXAMPLES", repo / "examples")
    monkeypatch.setattr(module, "STAGED_ROOT", repo / "out" / "e1" / "staged")
    monkeypatch.setattr(module, "_design_tests", lambda design: (7, 5))

    kwargs = dict(design="counter", sample_id="counter__x", rtl_source=mutant, seed=20261112)
    target = module._stage_mutant(**kwargs)
    expected = (target / "Makefile").read_text(encoding="utf-8")

    # 模拟上一版写死旧 bind-mount 路径的 Makefile
    stale = expected.replace(
        "include $(REPO_ROOT)/examples/common.mk",
        "include /mnt/wsl/docker-desktop-bind-mounts/Ubuntu/deadbeef/examples/common.mk",
    )
    (target / "Makefile").write_text(stale, encoding="utf-8")

    second = module._stage_mutant(**kwargs)
    assert second == target
    healed = (target / "Makefile").read_text(encoding="utf-8")
    assert healed == expected
    body = [
        line for line in healed.splitlines() if line.strip() and not line.lstrip().startswith("#")
    ]
    assert not any("docker-desktop-bind-mounts" in line for line in body)


def test_marker_still_guards_sample_copy(tmp_path: Path):
    """自愈只重写 Makefile：样本副本（rtl/verification）不应被反复覆盖。"""
    module = _load_datasets()
    repo, _design_dir, mutant = _fake_layout(tmp_path)
    import unittest.mock as mock

    with mock.patch.object(module, "REPO_ROOT", repo), mock.patch.object(
        module, "EXAMPLES", repo / "examples"
    ), mock.patch.object(
        module, "STAGED_ROOT", repo / "out" / "e1" / "staged"
    ), mock.patch.object(
        module, "_design_tests", lambda design: (7, 5)
    ):
        target = module._stage_mutant(
            design="counter", sample_id="counter__x", rtl_source=mutant, seed=20261112
        )
        edited = target / "rtl" / "counter__x.sv"
        edited.write_text("// 本地改动\n", encoding="utf-8")
        module._stage_mutant(
            design="counter", sample_id="counter__x", rtl_source=mutant, seed=20261112
        )
    assert edited.read_text(encoding="utf-8") == "// 本地改动\n"


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(pytest.main([__file__, "-q"]))
