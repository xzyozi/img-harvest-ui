import logging

from PIL import Image, UnidentifiedImageError
import pytest
import requests

from app.services.search import describe_error, log_failure, validate_search_url
from scraper.http_client import (
    DisallowedByRobotsError,
    EmptyResponseError,
    NotAnImageError,
    ResponseTooLargeError,
    UnexpectedContentTypeError,
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("https://example.com/a", "https://example.com/a"),
        ("http://example.com", "http://example.com"),
        ("  https://example.com/a?x=1  ", "https://example.com/a?x=1"),
    ],
)
def test_validate_search_url_accepts_http_urls(text: str, expected: str) -> None:
    assert validate_search_url(text) == expected


@pytest.mark.parametrize(
    "text",
    ["", "   ", "example.com", "ftp://example.com/a", "file:///etc/passwd", "javascript:alert(1)", "https://", "//example.com"],
)
def test_validate_search_url_rejects_other_input(text: str) -> None:
    assert validate_search_url(text) is None


def _http_error(status: int | None) -> requests.HTTPError:
    if status is None:
        return requests.HTTPError("no response")
    response = requests.Response()
    response.status_code = status
    return requests.HTTPError(response=response)


def test_describe_error_timeout() -> None:
    assert "タイムアウト" in describe_error(requests.Timeout())


def test_describe_error_http_status_is_shown() -> None:
    assert "HTTP 404" in describe_error(_http_error(404))
    assert "HTTP 503" in describe_error(_http_error(503))


def test_describe_error_http_403_explains_that_the_site_may_refuse_automated_access() -> None:
    message = describe_error(_http_error(403))
    assert "HTTP 403" in message
    assert "拒否" in message
    assert "可能性" in message  # サイトの意図を断定しない


def test_describe_error_http_429_suggests_retrying_later() -> None:
    message = describe_error(_http_error(429))
    assert "HTTP 429" in message
    assert "時間をおいて" in message


@pytest.mark.parametrize("status", [400, 401, 404, 410, 500, 502, 503])
def test_describe_error_other_http_statuses_keep_the_generic_message(status: int) -> None:
    message = describe_error(_http_error(status))
    assert f"HTTP {status}" in message
    assert "拒否" not in message
    assert "時間をおいて" not in message


def test_describe_error_http_without_response() -> None:
    message = describe_error(_http_error(None))
    assert "サーバーがエラー" in message
    assert "HTTP" not in message


def test_describe_error_connection() -> None:
    assert "接続できません" in describe_error(requests.ConnectionError())


def test_describe_error_ssl_certificate_error_explains_the_remedy() -> None:
    """SSLError は ConnectionError の子クラスだが、「接続できない」とは別の原因と対処を示す。"""
    message = describe_error(requests.exceptions.SSLError("CERTIFICATE_VERIFY_FAILED"))
    assert "証明書" in message
    assert "REQUESTS_CA_BUNDLE" in message
    assert "ca_bundle" not in message  # アプリの設定としては扱わない
    assert "接続できません" not in message


def test_describe_error_other_includes_type_and_message() -> None:
    assert describe_error(ValueError("bad")) == "ValueError: bad"


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (ResponseTooLargeError("応答が大きすぎます"), "応答が大きすぎます。"),
        (UnexpectedContentTypeError("HTMLではない応答です(Content-Type: image/png)"), "image/png"),
        (EmptyResponseError("応答の本文が空です"), "応答の本文が空です。"),
        (DisallowedByRobotsError("robots.txt により取得が許可されていません"), "robots.txt"),
        (NotAnImageError("画像ではない応答です(Content-Type: text/html)"), "画像ではない応答です"),
    ],
)
def test_describe_error_fetch_errors_show_their_message(error: Exception, expected: str) -> None:
    assert expected in describe_error(error)
    assert "FetchError" not in describe_error(error)  # 型名ではなく、利用者向けのメッセージを出す


def test_describe_error_undecodable_image() -> None:
    message = describe_error(UnidentifiedImageError("cannot identify image file"))
    assert "画像として読み込めません" in message
    assert "cannot identify" not in message


def test_describe_error_decompression_bomb() -> None:
    assert "大きすぎる" in describe_error(Image.DecompressionBombError("too many pixels"))


# --- log_failure ---


def _failing_connection() -> requests.ConnectionError:
    try:
        raise OSError("connection refused")
    except OSError as cause:
        error = requests.ConnectionError("HTTPConnectionPool(host='x', port=1): Max retries exceeded ...")
        error.__cause__ = cause
        return error


def test_log_failure_is_a_single_readable_line_by_default(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="app.services.search"):
        log_failure("collect", _failing_connection())

    assert len(caplog.records) == 1
    record = caplog.records[0]
    assert record.levelno == logging.WARNING
    assert record.exc_info is None  # スタックトレースを付けない
    message = record.getMessage()
    assert "collect failed" in message
    assert "サーバーに接続できませんでした" in message  # 利用者向けの説明
    assert "ConnectionError" in message  # 型名は残す
    assert "HTTPConnectionPool" not in message  # requests 内部の長い文字列は出さない


def test_log_failure_adds_the_stack_trace_only_at_debug_level(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.DEBUG, logger="app.services.search"):
        log_failure("collect", _failing_connection())

    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    details = [r for r in caplog.records if r.levelno == logging.DEBUG]
    assert len(warnings) == 1
    assert warnings[0].exc_info is None
    assert len(details) == 1
    assert details[0].exc_info is not None  # 調査用に、原因の例外が残る
    logged = details[0].exc_info[1]
    assert logged is not None
    assert "connection refused" in repr(logged.__cause__)
