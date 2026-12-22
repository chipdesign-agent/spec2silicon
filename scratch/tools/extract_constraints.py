#!/usr/bin/env python3
"""从 transcript 里精确还原用户对 execution_infra_store / Sandbox / Lease 的约束原话。

只取 role=user 的消息，避免把我自己写的话当成用户裁决。
"""

import json
from pathlib import Path

SRC = Path("/mnt/c/Users/aw/.qoder/cache/projects/chipdesign-agent-1fe66e26/conversation-history/feeb287c/feeb287c.jsonl")
OUT = Path("/mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scratch/tools/user_constraints.md")

KEYS = [
    "execution_infra_store", "不得删", "不要删", "不许删", "保持不动", "不动",
    "ResourceLease", "WorkerLease", "Sandbox", "Lease", "Phase 2", "生产引用",
    "Canvas", "双 Canvas", "B-3", "ENV-01",
]

user_msgs = []
with SRC.open(encoding="utf-8") as fh:
    for ln, line in enumerate(fh, 1):
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        role = rec.get("role") or (rec.get("message") or {}).get("role")
        if role != "user":
            continue
        msg = rec.get("message") or {}
        parts = msg.get("content")
        texts = []
        if isinstance(parts, str):
            texts.append(parts)
        elif isinstance(parts, list):
            for p in parts:
                if isinstance(p, dict) and p.get("type") == "text":
                    texts.append(p.get("text", ""))
                elif isinstance(p, str):
                    texts.append(p)
        body = "\n".join(t for t in texts if t)
        if body.strip():
            user_msgs.append((ln, body))

lines = ["# 用户约束原话索引（只取 role=user）", ""]
for i, (ln, body) in enumerate(user_msgs, 1):
    hits = [k for k in KEYS if k in body]
    if not hits:
        continue
    lines.append(f"## [Q{i}] jsonl-line {ln}  (命中: {', '.join(hits)})")
    lines.append("```text")
    lines.append(body[:4000])
    lines.append("```")
    lines.append("")

OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
print(f"user msgs={len(user_msgs)} matched written to {OUT}")
