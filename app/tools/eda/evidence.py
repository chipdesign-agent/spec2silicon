"""EDA 报告溯源与受限文件归档；不将进程退出码当作验证结论。"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.errors import ConfigurationError, IsolationUnavailableError
from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind
from app.models.execution import ExecutionResult
from app.runtime.process import ProcessExecutor
from app.storage.artifact_store import ArtifactStore

EDAStatus = Literal["OK", "NOT_INSTALLED", "UNSUPPORTED", "ERROR", "TIMEOUT", "LICENSE_UNAVAILABLE"]


class ReportLine(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    artifact: ArtifactRef
    line: int = Field(ge=1)
    text: str


def identifier(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", value):
        raise ConfigurationError("仅接受简单 HDL 标识符", value=value)
    return value


def require_isolation(executor: ProcessExecutor, *, untrusted: bool) -> None:
    if untrusted and not executor.sandboxed:
        raise IsolationUnavailableError("不可信 EDA 输入必须在 Docker 隔离中执行")


def artifact_file(store: ArtifactStore, run_id: str, root: Path, relative: str,
                  *, kind: ArtifactKind = ArtifactKind.BACKEND,
                  max_bytes: int = 256 * 1024**2) -> ArtifactRef:
    path = root / relative
    if (path.is_symlink() or not path.resolve().is_relative_to(root.resolve())
            or not path.is_file() or not 0 < path.stat().st_size <= max_bytes):
        raise ConfigurationError("EDA 产物缺失、越界、为空或超过限额", file=relative)
    return store.put_file(run_id=run_id, name=re.sub(r"[^A-Za-z0-9_-]", "_", relative),
                          source=path, kind=kind)


def execution_artifact(store: ArtifactStore, run_id: str, result: ExecutionResult,
                       *, name: str = "execution") -> ArtifactRef:
    return store.put_json(run_id=run_id, name=name, payload=result.model_dump(mode="json"))


def line_evidence(ref: ArtifactRef, lines: list[str], index: int) -> ReportLine:
    return ReportLine(artifact=ref, line=index + 1, text=lines[index])


def exclusive_text(path: Path, text: str) -> None:
    with path.open("x", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
