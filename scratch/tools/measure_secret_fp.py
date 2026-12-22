"""测量 input_view._SECRET_PATTERNS 在真实语料上的误报率。

目的：在把 assert_no_secrets 接进生产提示词链之前，先量化它会不会
把合法的 RTL / 日志 / 录制 prompt 判成"含密钥"从而 fail-closed 打断流程。
只读，不写任何产品文件。
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

REPO = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()

# 与 app/agent/input_view.py 逐字一致
PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("sk-", re.compile(r"\bsk-[A-Za-z0-9_-]{16,}")),
    ("kv", re.compile(r"\b(?:api[_-]?key|token|secret|password)\s*[:=]\s*\S{8,}", re.IGNORECASE)),
    ("bearer", re.compile(r"\bBearer\s+[A-Za-z0-9._-]{16,}")),
    ("akia", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
)


def scan(name: str, texts: list[tuple[Path, str]]) -> tuple[int, int, list[str]]:
    files = 0
    hits: list[str] = []
    for path, text in texts:
        matched = False
        for label, pat in PATTERNS:
            for m in pat.finditer(text):
                matched = True
                line = text.count("\n", 0, m.start()) + 1
                snippet = " ".join(m.group(0).split())[:90]
                hits.append(f"  [{label}] {path.relative_to(REPO)}:{line} :: {snippet}")
        files += int(matched)
    print(f"--- {name}: {len(texts)} 份文本, {files} 份命中, {len(hits)} 处 ---")
    for row in hits[:12]:
        print(row)
    if len(hits) > 12:
        print(f"  ...（另有 {len(hits) - 12} 处）")
    return files, len(texts), hits


def read_globs(patterns: tuple[str, ...]) -> list[tuple[Path, str]]:
    out: list[tuple[Path, str]] = []
    for glob in patterns:
        for path in REPO.glob(glob):
            if not path.is_file():
                continue
            try:
                out.append((path, path.read_text(encoding="utf-8", errors="replace")))
            except OSError:
                pass
    return out


def read_recordings(root: Path) -> list[tuple[Path, str]]:
    out: list[tuple[Path, str]] = []
    if not root.is_dir():
        return out
    for path in root.rglob("*.json"):
        try:
            payload = json.loads(path.read_text(encoding="utf-8", errors="replace"))
        except (OSError, ValueError):
            continue
        if not isinstance(payload, dict):
            continue
        prompt = payload.get("prompt")
        hint = payload.get("hint")
        if isinstance(prompt, str) and prompt:
            blob = prompt + "\n" + (hint if isinstance(hint, str) else "")
            out.append((path, blob))
    return out


def main() -> int:
    print(f"repo = {REPO}")
    tally = Counter()

    for name, glob in (
        ("examples RTL (.sv)", ("examples/**/*.sv",)),
        ("examples 测试台 (.py)", ("examples/**/*.py",)),
        ("bench 语料", ("bench/**/*.py", "bench/**/*.json")),
        ("app 模型/参考实现", ("app/models/**/*.py",)),
        ("docs 示例", ("docs/*.md", "README.md", "AGENTS.md")),
    ):
        f, n, h = scan(name, read_globs(glob))
        tally[name] = (f, n, len(h))

    # scratch 体量太大（900+ run 目录、chrome profile），仅在显式开启时扫
    roots = [REPO / "runs", REPO / "artifacts"]
    if "--with-scratch" in sys.argv:
        roots.append(REPO / "scratch")
    for root in roots:
        recs = read_recordings(root)
        if recs:
            f, n, h = scan(f"录制 prompt ({root.name})", recs)
            tally[f"录制 prompt ({root.name})"] = (f, n, len(h))

    print("\n=== 汇总 ===")
    for k, (f, n, h) in tally.items():
        pct = (100.0 * f / n) if n else 0.0
        print(f"{k:34s} 命中文件 {f:5d}/{n:5d} ({pct:5.1f}%)  处数 {h}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
