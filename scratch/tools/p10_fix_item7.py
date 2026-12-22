"""更正 PROGRESS.md Phase 10 第七节第 7 条：容器遗留改为实测结论（原写法未经核查）。

只替换这一处，逐行按 CRLF 处理，其余字节不动。
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
prog = ROOT / "PROGRESS.md"
raw = prog.read_bytes()
before_len = len(raw)
crlf = b"\r" + b"\n"

old = (
    "7. 遗留：`cda-eda:formal` / `cda-eda:6.9` 本轮起的临时容器尚未回收（`scripts/reclaim_containers.py`；\r\n"
    "   注意该工具对 `docker run` 直起、无 `cda.managed` 标签的实例判 foreign，需逐名核对）。\r\n"
).encode("utf-8")

new = (
    "7. 容器遗留核查（改为实测结论，原写法未经核查）：\r\n"
    "   `docker ps -a --filter ancestor=cda-eda:6.9` 与 `--filter ancestor=cda-eda:formal` **均为空**\r\n"
    "   （`docker ps -aq | wc -l` = 9，全是更早阶段的实例），本轮 EDA 容器都走 `--rm`，无遗留。\r\n"
    "   `scripts/reclaim_containers.py` 干跑：`owned=2 / foreign(ignored)=7 / will remove=2`，候选是\r\n"
    "   `cda-v3`、`cda-web`（`cda-app:1.0`，Exited 2 天）。**本轮未执行 `--apply`**：\r\n"
    "   删除更早阶段遗留实例不属于 Phase 10 的授权面，且 `docker rm -v` 会连带匿名卷，需人工确认。\r\n"
).encode("utf-8")

count = raw.count(old)
assert count == 1, f"锚点命中 {count} 次，预期 1 次，先人工核对再改"
prog.write_bytes(raw.replace(old, new))
after = prog.read_bytes()
print(f"PROGRESS.md: {before_len} -> {len(after)} bytes")
print(f"  CRLF {raw.count(crlf)} -> {after.count(crlf)}")
