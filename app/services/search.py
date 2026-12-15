"""検索入力の検証と、通信エラーの利用者向けメッセージ。UI に依存しない。"""

from urllib.parse import urlparse

import requests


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
    return f"{type(exc).__name__}: {exc}"
