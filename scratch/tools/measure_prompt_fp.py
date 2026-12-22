"""用真实语料构造生产 prompt，再扫 _SECRET_PATTERNS —— 测"接线后会不会打断 E1"。

只读：不写产品文件、不调 LLM、不跑仿真。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from app.agent.input_view import _SECRET_PATTERNS  # noqa: E402
from app.agent.prompts import build_debug_prompt, build_rtl_prompt  # noqa: E402
from app.models.specification import DesignSpec  # noqa: E402

print(f"repo = {REPO}")

specs: list[tuple[str, DesignSpec]] = []
for yaml_path in sorted(REPO.glob("examples/*/spec.yaml")) + sorted(
    REPO.glob("examples/*/spec.yml")
):
    try:
        raw = yaml_path.read_text(encoding="utf-8")
        spec = DesignSpec.model_validate_json(
            json.dumps(yaml.safe_load(raw), ensure_ascii=False)
        )
        specs.append((yaml_path.parent.name, spec))
    except Exception as exc:  # 降级：spec 形态不一致时记录而不是中断
        print(f"  [skip] {yaml_path.parent.name}: {type(exc).__name__}: {str(exc)[:100]}")

print(f"载入 spec：{len(specs)} 个")

hits_total = 0
cases_total = 0
for name, spec in specs:
    # 真实 RTL：把该示例目录下所有 .sv 都当作"上一版 RTL"喂进 debug prompt
    rtl_files = sorted((REPO / "examples" / name).rglob("*.sv"))
    for rtl_path in rtl_files:
        try:
            rtl = rtl_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for mode in ("strict", "soft"):
            try:
                rendered = build_debug_prompt(
                    spec,
                    rtl=rtl,
                    failure_report=f"results.xml: tests=17 failures=2（来自 {name}）",
                    contract_mode=mode,
                )
            except Exception as exc:
                print(f"  [build-fail] {name}/{mode}: {type(exc).__name__}: {str(exc)[:80]}")
                continue
            cases_total += 1
            for pat in _SECRET_PATTERNS:
                for m in pat.finditer(rendered.text):
                    hits_total += 1
                    line = rendered.text.count("\n", 0, m.start()) + 1
                    snippet = " ".join(m.group(0).split())[:90]
                    print(
                        f"  [HIT-debug-{mode}] {rtl_path.relative_to(REPO)}:{line} :: {snippet}"
                    )
    try:
        rp = build_rtl_prompt(spec, feedback="")
    except Exception:
        continue
    cases_total += 1
    for pat in _SECRET_PATTERNS:
        for m in pat.finditer(rp.text):
            hits_total += 1
            print(f"  [HIT-rtl] {name} :: {' '.join(m.group(0).split())[:80]}")

print(f"\n=== 生产 prompt 口径：{cases_total} 个 prompt，密钥检出 {hits_total} 处 ===")
