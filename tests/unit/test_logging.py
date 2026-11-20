"""日志测试：JSON 行必须带 run_id / phase。"""

from __future__ import annotations

import io
import json
import logging

from app.models.enums import Phase
from app.observability.logging import bind_run_id, configure_logging, get_logger


def test_json_log_contains_run_id_phase_and_extra_fields():
    stream = io.StringIO()
    configure_logging(json_output=True, stream=stream, force=True, level=logging.DEBUG)

    with bind_run_id("run-abc", Phase.PHASE_1):
        get_logger("unit.test").info("hello", extra={"artifact": "artifact://x"})

    payload = json.loads(stream.getvalue().strip().splitlines()[-1])
    assert payload["run_id"] == "run-abc"
    assert payload["phase"] == "PHASE_1"
    assert payload["msg"] == "hello"
    assert payload["artifact"] == "artifact://x"
    assert payload["logger"] == "chipdesign.unit.test"


def test_run_id_is_absent_outside_binding_context():
    stream = io.StringIO()
    configure_logging(json_output=True, stream=stream, force=True)

    get_logger("unit.test").info("no run")

    payload = json.loads(stream.getvalue().strip().splitlines()[-1])
    assert payload["run_id"] is None
    assert payload["phase"] is None


def test_text_formatter_keeps_run_id_visible():
    stream = io.StringIO()
    configure_logging(json_output=False, stream=stream, force=True)

    with bind_run_id("run-text-1", Phase.PHASE_9):
        get_logger("unit.text").warning("disk full?")

    line = stream.getvalue().strip()
    assert "run-text-1" in line
    assert "WARNING" in line
    assert "disk full?" in line


def test_configure_logging_is_idempotent_without_force():
    stream = io.StringIO()
    configure_logging(json_output=True, stream=stream, force=True)
    configure_logging(json_output=True, stream=stream)
    configure_logging(json_output=True, stream=stream)

    handlers = logging.getLogger("chipdesign").handlers
    assert len(handlers) == 1
