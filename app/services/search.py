"""検索入力の検証と、通信エラーの利用者向けメッセージ。UI に依存しない。"""

import logging
from urllib.parse import urlparse

from PIL import Image, UnidentifiedImageError
import requests

from app.services.image_loader import ImageExcludedError
from scraper.http_client import FetchError

logger = logging.getLogger(__name__)


def validate_search_url(text: str) -> str | None:
    """前後の空白を除いた http(s) URL を返す。http(s) の URL でなければ None。"""
    url = text.strip()
    parts = urlparse(url)
    if parts.scheme in ("http", "https") and parts.netloc:
        return url
    return None


def describe_error(exc: Exception) -> str:
    """通信エラーを画面に出す日本語メッセージへ変換する。"""
    if isinstance(exc, requests.Timeout):
        return "タイムアウトしました。時間をおいて再試行してください。"
    if isinstance(exc, requests.HTTPError):
        status = exc.response.status_code if exc.response is not None else None
        if status == 403:
            return "サイトが取得を拒否しました(HTTP 403)。自動での取得が許可されていない可能性があります。"
        if status == 429:
            return "アクセスが多すぎるため、サイトが制限しました(HTTP 429)。時間をおいて再試行してください。"
        return f"サーバーがエラーを返しました(HTTP {status})。" if status else "サーバーがエラーを返しました。"
    if isinstance(exc, requests.exceptions.SSLError):
        # SSLError は ConnectionError の子クラスのため、先に判定する
        return (
            "証明書を検証できませんでした。社内ネットワークなどで通信が中継されている場合は、"
            "環境変数 REQUESTS_CA_BUNDLE に、必要な証明書(PEM 形式)のファイルを指定してください。"
        )
    if isinstance(exc, requests.ConnectionError):
        return "サーバーに接続できませんでした。"
    if isinstance(exc, FetchError):
        return (
            f"{exc}。"  # 応答の問題(サイズ超過、HTML ではない、本文が空、robots.txt)。メッセージは日本語で作られている
        )
    if isinstance(exc, ImageExcludedError):
        return str(exc)
    if isinstance(exc, Image.DecompressionBombError):
        return "画像が大きすぎるため、読み込みを中止しました。"
    if isinstance(exc, UnidentifiedImageError):
        return "画像として読み込めませんでした(形式を判別できません)。"
    return f"{type(exc).__name__}: {exc}"


def log_failure(action: str, exc: Exception) -> None:
    """通信などの失敗をログに残す。

    ありふれた失敗(接続できない、HTTP エラーなど)で長いスタックトレースを出さないよう、警告は1行にする。
    スタックトレースは、DEBUG が有効なときだけ付ける(調査用)。
    """
    logger.warning("%s failed: %s (%s)", action, describe_error(exc), type(exc).__name__)
    if logger.isEnabledFor(logging.DEBUG):
        logger.debug("%s failure detail", action, exc_info=exc)
