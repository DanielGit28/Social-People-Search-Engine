import json
import logging

import structlog

from core.logs import configure_logging, get_logger


def test_json_logs_carry_common_fields(capsys):
    configure_logging("test-svc", "test", json=True)
    structlog.contextvars.bind_contextvars(trace_id="abc123")
    try:
        get_logger("t").info("thing.happened", duration_ms=1.5)
    finally:
        structlog.contextvars.clear_contextvars()
    line = capsys.readouterr().out.strip().splitlines()[-1]
    record = json.loads(line)
    assert record["event"] == "thing.happened"
    assert record["service"] == "test-svc"
    assert record["env"] == "test"
    assert record["trace_id"] == "abc123"
    assert record["level"] == "info"
    assert record["duration_ms"] == 1.5
    assert "ts" in record


def test_stdlib_loggers_are_routed_through_structlog(capsys):
    configure_logging("test-svc", "test", json=True)
    logging.getLogger("uvicorn.error").warning("from stdlib")
    record = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert record["event"] == "from stdlib"
    assert record["service"] == "test-svc"
