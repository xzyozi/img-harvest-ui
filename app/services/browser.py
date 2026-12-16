"""URL を外部のブラウザで開く。UI に依存しない。

旧版(SC_Viewer v13)は、決め打ちの Chrome で開き、開けなければ既定のブラウザで開いていた。
ここでは、設定でブラウザの実行ファイルを指定できるようにし、未指定または開けないときは既定のブラウザを使う。
"""

import logging
from pathlib import Path
from urllib.parse import urlparse
import webbrowser

logger = logging.getLogger(__name__)


def is_openable(url: str) -> bool:
    """ブラウザへ渡してよい URL か。http(s) だけを許す(file: や javascript: などは渡さない)。"""
    parts = urlparse(url.strip())
    return parts.scheme in ("http", "https") and bool(parts.netloc)


def _open_with(path: str, url: str) -> bool:
    # 実行ファイルへ URL を引数として渡す。シェルを経由しないため、URL の記号が解釈されない
    return webbrowser.BackgroundBrowser(path).open(url)


def _open_default(url: str) -> bool:
    return webbrowser.open(url)


def open_url(url: str, browser_path: str = "") -> bool:
    """url をブラウザで開く。開けたら True。

    browser_path が空でなく、実在するファイルなら、そのブラウザで開く。開けなければ既定のブラウザで開く。
    http(s) 以外の URL は開かず、False を返す。
    """
    url = url.strip()
    if not is_openable(url):
        logger.warning("ブラウザで開けない URL のため、開かない(http/https 以外)")
        return False
    path = browser_path.strip()
    if path:
        if Path(path).is_file():
            try:
                if _open_with(path, url):
                    return True
            except OSError as exc:
                logger.warning("指定のブラウザを起動できないため、既定のブラウザで開く: %s", type(exc).__name__)
            else:
                logger.warning("指定のブラウザで開けないため、既定のブラウザで開く")
        else:
            logger.warning("指定のブラウザが見つからないため、既定のブラウザで開く: %s", Path(path).name)
    try:
        return bool(_open_default(url))
    except webbrowser.Error as exc:
        logger.warning("既定のブラウザで開けない: %s", exc)
        return False
