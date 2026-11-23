"""汇总 artifacts/ 下 isolation.effective=docker 的阶梯批次（只读，不写任何证据文件）。"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ART = ROOT / "artifacts"


def main() -> int:
    rows = []
    for path in sorted(ART.glob("run-*/ladder/v0001/ladder.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        iso = payload.get("isolation") or {}
        if iso.get("effective") != "docker":
            continue
        for row in payload.get("rows", []):
            arts = row.get("artifacts") or {}
            rows.append(
                {
                    "batch": payload["batch_id"],
                    "image": iso.get("image"),
                    "unsafe": iso.get("unsafe"),
                    "blocked": payload.get("blocked"),
                    "design": row["design"],
                    "test_id": row["test_id"],
                    "rep": row["repetition"],
                    "status": row["status"],
                    "flaky": row["flaky"],
                    "counts": row.get("counts"),
                    "rtl": (arts.get("rtl") or {}).get("checksum", "")[7:19],
                    "test": (arts.get("test") or {}).get("checksum", "")[7:19],
                    "results": (arts.get("results") or {}).get("checksum", "")[7:19],
                }
            )
    for item in rows:
        counts = item["counts"]
        counted = "-" if counts is None else f"{counts['tests']}/{counts['failures']}/{counts['skipped']}"
        print(
            f"{item['batch'][4:]} | {item['design']:10s} | {item['test_id']:7s} | r{item['rep']} | "
            f"{item['status']:5s} | {counted:5s} | rtl {item['rtl']} | test {item['test']} | "
            f"res {item['results']} | blocked={item['blocked']} flaky={item['flaky']} "
            f"unsafe={item['unsafe']} img={item['image']}"
        )
    print(f"TOTAL docker rows: {len(rows)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
