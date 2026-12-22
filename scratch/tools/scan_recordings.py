"""扫描既有 LLM 录制：接了出向密钥门禁后，replay 会不会被历史录制卡住。

结构事实（app/agent/recording.py）：录制只存 ``prompt_sha256``，**不存 prompt 正文**；
因此“历史 prompt 会不会触发门禁”只能靠重建（measure_prompt_fp.py，已验 0 命中）。
本脚本扫的是 ``response``：模型输出的 RTL / 补丁会被回灌进后续 debug prompt，
那才是历史数据里唯一可能把门禁踩响的来源。

纪律：只输出命中计数、文件、行号与**已掩码**的片段，绝不回显疑似凭据明文。
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

REPO = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()

PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("sk-", re.compile(r"\bsk-[A-Za-z0-9_-]{16,}")),
    (
        "kv",
        re.compile(r"\b(?:api[_-]?key|token|secret|password)\s*[:=]\s*\S{8,}", re.IGNORECASE),
    ),
    ("bearer", re.compile(r"\bBearer\s+[A-Za-z0-9._-]{16,}")),
    ("akia", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
)


def mask(value: str) -> str:
    """保留键名与首尾各 2 字符，中间打码——便于判断真密or 误报，不外泄明文。"""
    flat = " ".join(value.split())
    if len(flat) <= 8:
        return flat[:3] + "***"
    return f"{flat[:5]}***{flat[-3:]}（{len(flat)} 字符）"


def main() -> int:
    roots = sorted(REPO.glob("out/records*"))
    if not roots:
        print(f"未找到录制目录：{REPO}/out/records*")
        return 1

    total_files = 0
    bad_files = 0
    per_rule: Counter[str] = Counter()
    examples: list[str] = []

    for root in roots:
        files = sorted(root.rglob("*.json"))
        n_bad = 0
        for path in files:
            try:
                payload = json.loads(path.read_text(encoding="utf-8", errors="replace"))
            except (OSError, ValueError):
                continue
            if not isinstance(payload, dict):
                continue
            response = payload.get("response")
            if not isinstance(response, str) or not response:
                continue
            total_files += 1
            hit = False
            for label, pat in PATTERNS:
                for m in pat.finditer(response):
                    hit = True
                    per_rule[label] += 1
                    if len(examples) < 25:
                        line = response.count("\n", 0, m.start()) + 1
                        examples.append(
                            f"  [{label}] {path.relative_to(REPO)}:{line} :: {mask(m.group(0))}"
                        )
            n_bad += int(hit)
        bad_files += n_bad
        flag = "!!" if n_bad else "ok"
        print(f"  [{flag}] {root.name}: {len(files)} 份，含命中 {n_bad}")

    print(f"\n=== 汇总：扫过 {total_files} 份 response，命中文件 {bad_files} ===")
    for rule, count in per_rule.most_common():
        print(f"  {rule}: {count} 处")
    for row in examples:
        print(row)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
