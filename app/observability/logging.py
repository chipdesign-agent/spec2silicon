"""统一日志配置。

要求（AGENTS.md 工程规范）：统一日志格式并带 run_id。
实现方式：``contextvars`` 保存 run_id，Formatter 自动注入，无需每处传参。
"""

from __future__ import annotations

import contextlib
import json
import logging
import sys
from collections.abc import Iterator
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

from app.security.redaction import redact_text

_run_id_var: ContextVar[str | None] = ContextVar("chipdesign_run_id", default=None)
_phase_var: ContextVar[str | None] = ContextVar("chipdesign_phase", default=None)

LOGGER_NAME = "chipdesign"
_CONFIGURED = False

_RESERVED_RECORD_KEYS = frozenset(
    vars(logging.LogRecord("x", logging.INFO, "x", 0, "x", None, None)).keys()
)


def get_run_id() -> str | None:
    return _run_id_var.get()


def set_run_id(run_id: str | None) -> None:
    _run_id_var.set(run_id)


def set_phase(phase: Any) -> None:
    """phase 可以是 int / 枚举 / 字符串，统一存字符串。"""
    if phase is None:
        _phase_var.set(None)
    elif hasattr(phase, "name"):
        _phase_var.set(f"{phase.name}")
    else:
        _phase_var.set(str(phase))


@contextlib.contextmanager
def bind_run_id(run_id: str, phase: Any = None) -> Iterator[None]:
    """在 with 块内为所有日志记录绑定 run_id / phase。"""
    run_token = _run_id_var.set(run_id)
    phase_token = _phase_var.set(None)
    try:
        if phase is not None:
            set_phase(phase)
        yield
    finally:
        _run_id_var.reset(run_token)
        _phase_var.reset(phase_token)


def _clean(value: Any) -> Any:
    """日志输出前的统一脱敏：字符串走 :func:`redact_text`，其余原样。"""

    return redact_text(value) if isinstance(value, str) else value


class JsonFormatter(logging.Formatter):
    """单行 JSON 日志，字段稳定，便于后续入库与检索。

    输出前统一脱敏：宿主路径、连接串、桶名、引擎版本与已配置的秘密值都不会
    出现在日志里（traceback 的每行同样处理）。
    """

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, tz=UTC).isoformat(
                timespec="milliseconds"
            ),
            "level": record.levelname,
            "logger": record.name,
            "run_id": _run_id_var.get() or getattr(record, "run_id", None),
            "phase": _phase_var.get(),
            "msg": redact_text(record.getMessage()),
        }
        for key, value in record.__dict__.items():
            if key not in _RESERVED_RECORD_KEYS and key not in {"run_id", "phase"}:
                payload[key] = _clean(value)
        if record.exc_info:
            payload["exc"] = redact_text(self.formatException(record.exc_info))
        return json.dumps(payload, ensure_ascii=False, default=str)


class TextFormatter(logging.Formatter):
    """人类可读格式，本地开发默认使用；附加字段以 ``key=value`` 追加。"""

    default_format = "%(asctime)s %(levelname)-7s [%(run_id)s] %(name)s: %(message)s"

    def __init__(self) -> None:
        super().__init__(fmt=self.default_format, datefmt="%Y-%m-%dT%H:%M:%S%z")

    def format(self, record: logging.LogRecord) -> str:
        record.run_id = _run_id_var.get() or getattr(record, "run_id", None) or "-"
        # 把 msg/args 归一成已脱敏的纯文本：重复 format 也不会二次拼接参数。
        record.msg = redact_text(record.getMessage())
        record.args = None
        base = super().format(record)
        extras = [
            f"{key}={_clean(value)}"
            for key, value in record.__dict__.items()
            if key not in _RESERVED_RECORD_KEYS and key not in {"run_id", "phase"}
        ]
        return f"{base} {' '.join(extras)}" if extras else base

    def formatException(self, exc_info: Any) -> str:
        return redact_text(super().formatException(exc_info))


def configure_logging(
    level: int | str = logging.INFO,
    *,
    json_output: bool = False,
    stream: Any = None,
    force: bool = False,
) -> logging.Logger:
    """幂等配置根 logger。重复调用不会叠加 handler。"""
    global _CONFIGURED
    root = logging.getLogger(LOGGER_NAME)
    if _CONFIGURED and not force:
        return root

    for handler in list(root.handlers):
        root.removeHandler(handler)

    handler = logging.StreamHandler(stream or sys.stderr)
    handler.setFormatter(JsonFormatter() if json_output else TextFormatter())
    root.addHandler(handler)
    root.setLevel(level)
    root.propagate = False
    _CONFIGURED = True
    return root


def get_logger(name: str | None = None) -> logging.Logger:
    """返回 ``chipdesign.<name>`` 形式的 logger。"""
    if not name:
        return logging.getLogger(LOGGER_NAME)
    if name.startswith(f"{LOGGER_NAME}."):
        return logging.getLogger(name)
    return logging.getLogger(f"{LOGGER_NAME}.{name}")


def log_extra(**fields: Any) -> dict[str, Any]:
    """构造结构化字段，配合 ``logger.info(msg, extra=log_extra(**fields))`` 使用。"""
    return dict(fields)
