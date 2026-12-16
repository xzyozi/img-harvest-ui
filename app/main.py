"""エントリーポイント。`uv run python -m app.main` で起動する。"""

from functools import partial
import logging
import sqlite3
import tkinter as tk

from app.logging_setup import configure_logging
from app.storage.database import DatabaseVersionError, connect
from app.storage.history import HistoryStore
from app.storage.settings import DEFAULT_CONFIG_PATH, DEFAULT_LOG_DIR, Settings, load_settings
from app.ui.main_window import MainWindow
from scraper import SurDeep_imgthread
from scraper.http_client import configure as configure_http
from scraper.plugins import load_plugins

logger = logging.getLogger(__name__)


def open_history(settings: Settings) -> tuple[sqlite3.Connection | None, HistoryStore | None]:
    """検索履歴の DB を開く。無効な設定、または開けないときは、(None, None) を返し、アプリは履歴なしで動く。"""
    if not settings.history_enabled:
        logger.info("検索履歴は設定で無効")
        return None, None
    path = settings.database_path()
    try:
        connection = connect(path)
    except (sqlite3.Error, OSError, DatabaseVersionError) as exc:
        logger.warning("データベースを開けないため、検索履歴を使わない: %s (%s)", path.name, type(exc).__name__)
        return None, None
    return connection, HistoryStore(connection, settings.history_max_entries)


def main() -> None:
    settings = load_settings()
    log_path = configure_logging(settings.log_level, DEFAULT_LOG_DIR if settings.log_to_file else None)
    configure_http(settings.http_config())
    load_plugins()
    logger.info(
        "started. config=%s log=%s level=%s", DEFAULT_CONFIG_PATH.name, log_path and log_path.name, settings.log_level
    )
    connection, history = open_history(settings)

    root = tk.Tk()
    try:
        MainWindow(
            root,
            settings,
            collect=partial(SurDeep_imgthread, include_svg=settings.include_svg),
            history=history,
        )
        root.mainloop()
    finally:
        if connection is not None:
            connection.close()
    logger.info("stopped")


if __name__ == "__main__":
    main()
