"""エントリーポイント。`uv run python -m app.main` で起動する。"""

from functools import partial
import logging
import tkinter as tk

from app.logging_setup import configure_logging
from app.storage.settings import DEFAULT_CONFIG_PATH, DEFAULT_LOG_DIR, load_settings
from app.ui.main_window import MainWindow
from scraper import SurDeep_imgthread
from scraper.http_client import configure as configure_http
from scraper.plugins import load_plugins

logger = logging.getLogger(__name__)


def main() -> None:
    settings = load_settings()
    log_path = configure_logging(settings.log_level, DEFAULT_LOG_DIR if settings.log_to_file else None)
    configure_http(settings.http_config())
    load_plugins()
    logger.info(
        "started. config=%s log=%s level=%s", DEFAULT_CONFIG_PATH.name, log_path and log_path.name, settings.log_level
    )

    root = tk.Tk()
    MainWindow(root, settings, collect=partial(SurDeep_imgthread, include_svg=settings.include_svg))
    root.mainloop()
    logger.info("stopped")


if __name__ == "__main__":
    main()
