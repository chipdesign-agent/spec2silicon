"""形式工具探测与追加登记；导入模块不会启动任何工具。"""
from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.errors import ConfigurationError, ToolNotInstalledError
from app.models.enums import ToolStatus
from app.runtime.process import ProcessExecutor
from app.runtime.workspace import file_lease, repository_root, scratch_root

PROBES = ("sby.version", "yosys.version", "z3.version", "yosys.slang")


def probe_formal_environment(executor: ProcessExecutor) -> dict[str, Any]:
    """仅在显式调用时串行探测；版本可见不等于组合已通过证明。"""
    records: list[dict[str, Any]] = []
    for key in PROBES:
        try:
            result = executor.run(key, timeout_s=30)
        except ToolNotInstalledError as exc:
            records.append({"key": key, "status": ToolStatus.NOT_INSTALLED.value,
                            "reason": str(exc)})
            continue
        usable = (result.exit_code == 0 and not result.timed_out
                  and not result.stdout_truncated and not result.stderr_truncated
                  and bool(result.combined_output.strip()))
        if key == "yosys.slang":
            usable = usable and "read_slang" in result.combined_output
            usable = usable and "No such command" not in result.combined_output
        records.append({"key": key, "status": (ToolStatus.OK if usable else
                                               ToolStatus.UNSUPPORTED).value,
                        "execution": result.model_dump(mode="json")})
    statuses = {record["status"] for record in records}
    status = (ToolStatus.NOT_INSTALLED if ToolStatus.NOT_INSTALLED.value in statuses
              else ToolStatus.UNSUPPORTED if ToolStatus.UNSUPPORTED.value in statuses
              else ToolStatus.OK)
    return {"schema_version": 1, "captured_at": datetime.now(UTC).isoformat(),
            "status": status.value, "isolation": "docker" if executor.sandboxed else "none",
            "image": executor.sandbox_image, "probes": records,
            "combination_verified": False}


def append_compat_record(report: dict[str, Any], evidence: Path) -> None:
    """只追加本次原始输出，拒绝没有落盘或与落盘不一致的报告。"""
    if json.loads(evidence.read_text(encoding="utf-8")) != report:
        raise ConfigurationError("环境登记与原始报告不一致")
    if {item["key"] for item in report.get("probes", [])} != set(PROBES):
        raise ConfigurationError("环境登记缺少探测项")
    compat = repository_root() / "COMPAT.md"
    text = json.dumps(report, ensure_ascii=False, indent=2)
    # 缩进代码块保留工具原始输出，同时避免输出闭合 Markdown 围栏。
    block = "\n".join("    " + line for line in text.splitlines())
    with (
        file_lease(scratch_root() / ".locks" / "compat-formal"),
        compat.open("a", encoding="utf-8") as stream,
    ):
        stream.write("\n### Phase 9 环境采集：" + report["captured_at"] + "\n\n")
        stream.write("原始报告：`" + str(evidence.relative_to(repository_root())) + "`\n\n")
        stream.write("仅登记探测输出，未锁定可用证明组合。\n\n" + block + "\n")
