"""修复上一次插入丢掉的 §12 标题行（partition 会把分隔符本身吞掉）。"""
from pathlib import Path

target = Path("COMPAT.md")
with target.open(encoding="utf-8", newline="") as handle:
    text = handle.read()

heading = "## 12. Phase 12：演示后端工具与 PDK"
if heading in text:
    print("heading_present: True（未改动）")
else:
    anchor = "状态：未探测；版本、输出、镜像 digest、PDK 组合均待实际登记。"
    if text.count(anchor) != 1:
        raise SystemExit(f"anchor 出现 {text.count(anchor)} 次，拒绝自动修复")
    head, _, tail = text.partition(anchor)
    rebuilt = head.rstrip("\r\n") + "\r\n\r\n" + heading + "\r\n\r\n" + tail
    with target.open("w", encoding="utf-8", newline="") as handle:
        handle.write(rebuilt)
    print("heading_restored: True")

with target.open(encoding="utf-8", newline="") as handle:
    after = handle.read()
raw = target.read_bytes()
print(f"lines={len(after.splitlines())}")
print(f"heading_count={after.count(heading)}")
print(f"section11={('## 11. Phase 11 波形与回归环境实测' in after)}")
print(f"lf={raw.count(bytes.fromhex('0a'))} crlf={raw.count(bytes.fromhex('0d0a'))}")
