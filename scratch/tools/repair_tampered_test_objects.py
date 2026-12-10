"""把测试篡改留下的 26 个坏对象按 fixture 原字节修复（仅 test profile）。

只处理同时满足以下全部条件的对象，其余一律拒绝并写入证据：

1. 当前字节恰好等于测试注入的 ``b"module fifo; tampered endmodule\\n"``；
2. 索引行里的 ``checksum`` 属于两个篡改测试的 ENTRY/UPDATED fixture；
3. 对象 key 的 ``design-<32hex>`` 命名空间在 ``platform_designs`` 中已不存在。

不做的事：不删索引行、不删 platform_design_files、不改任何 checksum 期望值。
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.api.v3.serve import load_service_environment
from app.models.artifacts import ArtifactRef
from app.persistence.artifact_index import MySQLSettings
from app.persistence.platform_db import PlatformDatabase, PlatformSettings
from app.storage.minio_backend import MinioArtifactBackend, MinioSettings

INJECTED = b"module fifo; tampered endmodule\n"
EVIDENCE = ROOT / "scratch" / "tamper-object-repair-result.json"


def _sha(raw: bytes) -> str:
    return f"sha256:{hashlib.sha256(raw).hexdigest()}"


def main() -> int:
    env = dict(os.environ)
    load_service_environment(env=env)
    env["CDA_MYSQL_PROFILE"] = "test"
    platform = PlatformSettings.from_env(env, profile="test")
    mysql = MySQLSettings.from_env(env, profile="test")
    minio = MinioSettings.from_env(env, profile="test")
    if platform is None or mysql is None or minio is None:
        raise SystemExit("test storage profile 未配置")
    if "test" not in platform.database or "test" not in minio.bucket:
        raise SystemExit("目标不是 test 库或 test 桶，拒绝写入")

    from tests.integration import test_design_api_mysql, test_design_diff_mysql

    fixtures = {
        _sha(raw): raw
        for module in (test_design_api_mysql, test_design_diff_mysql)
        for raw in (module.ENTRY.encode(), module.UPDATED.encode())
    }

    db = PlatformDatabase(platform)
    remote = MinioArtifactBackend(minio)
    with db.connection() as conn:
        rows = list(db.fetch_all(conn, f"SELECT * FROM `{mysql.table}` ORDER BY object_key"))
        retained = {str(row["design_id"]) for row in db.fetch_all(conn, "SELECT design_id FROM platform_designs")}

    repaired: list[dict[str, Any]] = []
    refused: list[dict[str, Any]] = []
    for row in rows:
        ref = ArtifactRef.from_manifest(
            {key: value for key, value in row.items() if key != "object_key"}
        )
        key = ref.relative_path
        try:
            current = remote.get(key)
        except Exception as exc:  # noqa: BLE001 - 缺失对象不在本脚本修复范围内
            refused.append({"key": key, "reason": f"unreadable:{type(exc).__name__}"})
            continue
        if len(current) == ref.size_bytes and _sha(current) == ref.checksum:
            continue
        reason: str | None = None
        if current != INJECTED:
            reason = "payload_is_not_test_tamper_bytes"
        elif ref.checksum not in fixtures:
            reason = "expected_checksum_is_not_a_test_fixture"
        elif not ref.run_id.startswith("design-") or ref.run_id.removeprefix("design-") in retained:
            reason = "namespace_still_has_a_design_row"
        if reason is not None:
            refused.append({"key": key, "reason": reason})
            continue
        original = fixtures[ref.checksum]
        remote.put(key, original, media_type=ref.media_type)
        restored = remote.get(key)
        if len(restored) != ref.size_bytes or _sha(restored) != ref.checksum:
            refused.append({"key": key, "reason": "restored_bytes_still_mismatch"})
            continue
        repaired.append({"key": key, "bytes": ref.size_bytes, "checksum": ref.checksum})

    payload = {
        "profile": "test",
        "database": platform.database,
        "bucket": minio.bucket,
        "scanned_rows": len(rows),
        "repaired_count": len(repaired),
        "refused_count": len(refused),
        "repaired": repaired,
        "refused": refused,
    }
    EVIDENCE.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: payload[key] for key in ("scanned_rows", "repaired_count", "refused_count")}))
    if refused:
        print(json.dumps(refused[:5], ensure_ascii=False, indent=2))
    return 0 if not refused else 1


if __name__ == "__main__":
    raise SystemExit(main())
