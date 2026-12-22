"""Phase 10 记账落盘（只追加 / 定点插入，不重写既有内容）：

- PROGRESS.md：纯 CRLF 文件（原 3451 行全部 CRLF），新节按 CRLF 追加。
- COMPAT.md：前 764 行 CRLF、后 169 行 LF（Phase 9 自动采集记录）。§9.5b 插在 §9.6 之前，按 CRLF 写入。
两个文件都先记录原有字节数与 sha256，写入后校验"原前缀逐字节保留"。
"""
from __future__ import annotations

import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def to_crlf(text: str) -> bytes:
    return text.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-8")


# ---------- PROGRESS.md：末尾追加 ----------
prog = ROOT / "PROGRESS.md"
orig = prog.read_bytes()
orig_size = len(orig)
block = to_crlf((ROOT / "scratch/tools/p10_progress_append.md").read_text(encoding="utf-8"))
assert orig.endswith(b"\r\n"), "PROGRESS.md 不以 CRLF 结尾，先人工确认再追加"
new = orig + b"\r\n" + block
prog.write_bytes(new)
assert new[:orig_size] == orig, "PROGRESS.md 原前缀被改动"
nl = bytes([10])
crnl = b"\r" + nl
print(f"PROGRESS.md: {orig_size} -> {len(new)} bytes (+{len(new) - orig_size})")
print(f"  lines {orig.count(nl)} -> {new.count(nl)}, CRLF {orig.count(crnl)} -> {new.count(crnl)}")
print(f"  prefix_bytes_kept=True, sha256_before={sha256(orig)[:16]}")

# ---------- COMPAT.md：在 §9.6 之前插入 ----------
comp = ROOT / "COMPAT.md"
corig = comp.read_bytes()
csize = len(corig)
anchor = "### 9.6 cda-eda:6.9".encode("utf-8")
idx = corig.find(anchor)
assert idx > 0, "找不到 §9.6 锚点"
# 回退到该行行首
start = corig.rfind(b"\n", 0, idx) + 1
ins = to_crlf((ROOT / "scratch/tools/p10_compat_append.md").read_text(encoding="utf-8"))
if not ins.endswith(b"\r\n"):
    ins += b"\r\n"
ins += b"\r\n"
cnew = corig[:start] + ins + corig[start:]
comp.write_bytes(cnew)
assert cnew[:start] == corig[:start] and cnew[start + len(ins):] == corig[start:], "COMPAT.md 既有内容被改动"
print(
    f"COMPAT.md: {csize} -> {len(cnew)} bytes (+{len(cnew) - csize}), "
    f"insert_at_line={corig[:start].count(bytes([10])) + 1}"
)
print(f"  head_and_tail_kept=True")
