from PIL import Image, UnidentifiedImageError
import pytest
import requests

from app.services.search import describe_error, validate_search_url
from scraper.http_client import (
    DisallowedByRobotsError,
    EmptyResponseError,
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


def test_describe_error_http_without_response() -> None:
    message = describe_error(_http_error(None))
    assert "サーバーがエラー" in message
    assert "HTTP" not in message


def test_describe_error_connection() -> None:
    assert "接続できません" in describe_error(requests.ConnectionError())


def test_describe_error_other_includes_type_and_message() -> None:
    assert describe_error(ValueError("bad")) == "ValueError: bad"


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (ResponseTooLargeError("応答が大きすぎます"), "応答が大きすぎます。"),
        (UnexpectedContentTypeError("HTMLではない応答です(Content-Type: image/png)"), "image/png"),
        (EmptyResponseError("応答の本文が空です"), "応答の本文が空です。"),
        (DisallowedByRobotsError("robots.txt により取得が許可されていません"), "robots.txt"),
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
