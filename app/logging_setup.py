"""ログの設定。コンソールと、ローテーション付きのファイル(data/logs/app.log)へ出す。"""

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

_HANDLER_TAG = "_img_harvest_ui_handler"
_FORMAT = "%(asctime)s %(levelname)-7s %(threadName)s %(name)s: %(message)s"

# 通信ライブラリの詳細ログは、DEBUG でも要約だけを見たいので抑える
_NOISY_LOGGERS = ("urllib3", "PIL", "asyncio")


def configure_logging(level: str = "INFO", log_dir: Path | None = None) -> Path | None:
    """ルートロガーを設定する。何度呼んでも、ハンドラーが重複しない。

    log_dir を指定すると、log_dir/app.log にも出す(1MB × 3世代)。書き込めない場合はコンソールだけにする。
    ファイルへ出す場合は、そのパスを返す。
    """
    root = logging.getLogger()
    for handler in list(root.handlers):
        if getattr(handler, _HANDLER_TAG, False):
            root.removeHandler(handler)
            handler.close()

    root.setLevel(getattr(logging, level.upper(), logging.INFO))
    formatter = logging.Formatter(_FORMAT)

    console = logging.StreamHandler()
    console.setFormatter(formatter)
    setattr(console, _HANDLER_TAG, True)
    root.addHandler(console)

    for name in _NOISY_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)

    if log_dir is None:
        return None
    log_path = log_dir / "app.log"
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(log_path, maxBytes=1024 * 1024, backupCount=3, encoding="utf-8")
    except OSError:
        logging.getLogger(__name__).warning("ログファイルを開けないため、コンソールだけに出す: %s", log_path.name)
        return None
    file_handler.setFormatter(formatter)
    setattr(file_handler, _HANDLER_TAG, True)
    root.addHandler(file_handler)
    return log_path
