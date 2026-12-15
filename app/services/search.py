"""検索入力の検証と、通信エラーの利用者向けメッセージ。UI に依存しない。"""

from urllib.parse import urlparse

from PIL import Image, UnidentifiedImageError
import requests

from scraper.http_client import FetchError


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
        return f"サーバーがエラーを返しました(HTTP {status})。" if status else "サーバーがエラーを返しました。"
    if isinstance(exc, requests.ConnectionError):
        return "サーバーに接続できませんでした。"
    if isinstance(exc, FetchError):
        return (
            f"{exc}。"  # 応答の問題(サイズ超過、HTML ではない、本文が空、robots.txt)。メッセージは日本語で作られている
        )
    if isinstance(exc, Image.DecompressionBombError):
        return "画像が大きすぎるため、読み込みを中止しました。"
    if isinstance(exc, UnidentifiedImageError):
        return "画像として読み込めませんでした(形式を判別できません)。"
    return f"{type(exc).__name__}: {exc}"
