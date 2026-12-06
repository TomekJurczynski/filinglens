import json

import pytest

from filinglens.logging import bind_request_id, clear_request_id, configure_logging, get_logger


def test_json_logs_carry_the_request_id(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("INFO", json_output=True)
    request_id = bind_request_id()
    get_logger("test").info("hello", answer=42)
    clear_request_id()
    record = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert record["event"] == "hello"
    assert record["answer"] == 42
    assert record["request_id"] == request_id
    assert record["level"] == "info"


def test_request_id_can_be_given_and_cleared(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("INFO", json_output=True)
    assert bind_request_id("abc123") == "abc123"
    clear_request_id()
    get_logger("test").info("after")
    record = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert "request_id" not in record


def test_level_filters_messages(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("WARNING", json_output=True)
    get_logger("test").info("quiet")
    assert capsys.readouterr().out == ""
