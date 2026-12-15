from collections.abc import Iterator
import logging
from pathlib import Path

import pytest

from app.logging_setup import _HANDLER_TAG, configure_logging


def _ours() -> list[logging.Handler]:
    return [h for h in logging.getLogger().handlers if getattr(h, _HANDLER_TAG, False)]


@pytest.fixture(autouse=True)
def _restore_logging() -> Iterator[None]:
    root = logging.getLogger()
    level = root.level
    others = [h for h in root.handlers if not getattr(h, _HANDLER_TAG, False)]
    yield
    for handler in _ours():
        root.removeHandler(handler)
        handler.close()
    root.setLevel(level)
    assert [h for h in root.handlers if not getattr(h, _HANDLER_TAG, False)] == others  # pytest のハンドラーは触らない
    logging.getLogger("urllib3").setLevel(logging.NOTSET)
    logging.getLogger("PIL").setLevel(logging.NOTSET)


def test_writes_to_log_file_in_utf8(tmp_path: Path) -> None:
    log_path = configure_logging("INFO", tmp_path / "logs")
    logging.getLogger("demo").info("日本語のメッセージ")
    for handler in _ours():
        handler.flush()

    assert log_path == tmp_path / "logs" / "app.log"
    text = log_path.read_text(encoding="utf-8")
    assert "日本語のメッセージ" in text
    assert "INFO" in text
    assert "demo" in text


def test_level_filters_messages(tmp_path: Path) -> None:
    log_path = configure_logging("WARNING", tmp_path)
    logging.getLogger("demo").info("hidden")
    logging.getLogger("demo").warning("shown")
    for handler in _ours():
        handler.flush()

    assert log_path is not None
    text = log_path.read_text(encoding="utf-8")
    assert "shown" in text
    assert "hidden" not in text


def test_debug_level_includes_debug_messages(tmp_path: Path) -> None:
    log_path = configure_logging("DEBUG", tmp_path)
    logging.getLogger("demo").debug("detail")
    for handler in _ours():
        handler.flush()
    assert log_path is not None
    assert "detail" in log_path.read_text(encoding="utf-8")


def test_calling_twice_does_not_duplicate_handlers(tmp_path: Path) -> None:
    configure_logging("INFO", tmp_path)
    configure_logging("INFO", tmp_path)
    assert len(_ours()) == 2  # コンソールとファイルが1つずつ


def test_without_log_dir_only_console_is_used() -> None:
    assert configure_logging("INFO", None) is None
    assert len(_ours()) == 1


def test_unwritable_log_dir_falls_back_to_console_only(tmp_path: Path) -> None:
    blocker = tmp_path / "blocker"
    blocker.write_text("file", encoding="utf-8")  # ディレクトリを作るべき場所にファイルがある
    assert configure_logging("INFO", blocker / "logs") is None
    assert len(_ours()) == 1


def test_noisy_libraries_are_quieted_even_in_debug(tmp_path: Path) -> None:
    configure_logging("DEBUG", tmp_path)
    assert logging.getLogger("urllib3").level == logging.WARNING
    assert logging.getLogger("PIL").level == logging.WARNING


def test_invalid_level_name_falls_back_to_info(tmp_path: Path) -> None:
    configure_logging("nonsense", tmp_path)
    assert logging.getLogger().level == logging.INFO
