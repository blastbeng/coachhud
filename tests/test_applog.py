"""The application log: a ring buffer, a file, redaction — and never a console.

The suite runs with ``COACHHUD_HOME`` pointed at a temporary folder (see
``tests/conftest.py``), so the file these tests write is thrown away with the session.
"""

from __future__ import annotations

import logging

from coachhud import applog


def test_install_creates_the_file_under_the_data_directory() -> None:
    path = applog.install()
    assert path is not None
    assert path == applog.log_file()
    assert path.parent.name == "logs"
    applog.logger(__name__).warning("a line for the log file")
    for handler in logging.getLogger(applog.ROOT_NAME).handlers:
        handler.flush()
    assert "a line for the log file" in path.read_text(encoding="utf-8")


def test_the_ring_keeps_the_newest_lines_and_can_be_read() -> None:
    applog.install()
    applog.clear()
    log = applog.logger("tests.ring")
    for index in range(5):
        log.info("line %d", index)
    lines = applog.recent()
    assert len(lines) == 5
    assert "line 0" in lines[0]
    assert "line 4" in lines[-1]


def test_the_ring_is_bounded() -> None:
    ring = applog.RingHandler(capacity=3)
    logger_ = logging.getLogger("coachhud.tests.bounded")
    logger_.propagate = False
    logger_.addHandler(ring)
    for index in range(6):
        logger_.info("entry %d", index)
    kept = [item.text for item in ring.snapshot()]
    assert kept == ["entry 3", "entry 4", "entry 5"]
    logger_.removeHandler(ring)


def test_a_key_in_a_line_is_redacted_before_it_is_stored() -> None:
    applog.install()
    applog.clear()
    # Built at runtime so the source file itself carries no key-shaped literal.
    fake_key = "sk-" + "live" + "0123456789abcdefghij"
    applog.logger("tests.secret").error("the provider rejected %s", fake_key)
    line = applog.recent()[-1]
    assert "0123456789abcdefghij" not in line
    assert "<redacted>" in line


def test_the_level_filter_hides_what_is_below_it() -> None:
    applog.install()
    applog.clear()
    log = applog.logger("tests.level")
    log.debug("too detailed")
    log.warning("worth a look")
    assert all("too detailed" not in line for line in applog.recent(minimum="INFO"))
    warnings = applog.recent(minimum="WARNING")
    assert len(warnings) == 1
    assert "worth a look" in warnings[0]


def test_installing_twice_does_not_stack_handlers() -> None:
    applog.install()
    applog.install()
    handlers = [
        handler
        for handler in logging.getLogger(applog.ROOT_NAME).handlers
        if isinstance(handler, applog.RingHandler)
    ]
    assert len(handlers) == 1


def test_no_stream_handler_is_installed_without_an_explicit_request(monkeypatch) -> None:
    monkeypatch.delenv(applog.STDERR_ENV, raising=False)
    applog.install()
    handlers = logging.getLogger(applog.ROOT_NAME).handlers
    assert all(
        isinstance(handler, applog.RingHandler) or handler.__class__.__name__ != "StreamHandler"
        for handler in handlers
    )


def test_clear_empties_the_buffer_only() -> None:
    applog.install()
    applog.logger("tests.clear").info("a line that stays on disk")
    applog.clear()
    assert applog.recent() == []
    assert applog.log_file().is_file()


def test_shutdown_releases_the_log_file_and_install_works_again() -> None:
    path = applog.install()
    assert path is not None
    applog.logger(__name__).warning("before the shutdown")
    applog.shutdown()
    assert logging.getLogger(applog.ROOT_NAME).handlers == []
    # The file is closed, so it can be removed: on Windows an open handle would refuse.
    path.unlink()
    assert applog.install() is not None
    applog.logger(__name__).warning("after the shutdown")
    assert "after the shutdown" in path.read_text(encoding="utf-8")
