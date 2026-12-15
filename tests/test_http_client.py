import logging
from collections.abc import Iterator
import threading

import pytest
import requests

from conftest import FakeResponse
from scraper import http_client
from scraper.http_client import (
    EmptyResponseError,
    HttpConfig,
    NotAnImageError,
    ResponseTooLargeError,
    UnexpectedContentTypeError,
)

PAGE = b'<html><body><img src="a.jpg"></body></html>'
REAL_GET = http_client._get  # conftest が _get を遮断する前の、本物の関数(import 時点で保持する)


def _serve(monkeypatch: pytest.MonkeyPatch, response: FakeResponse) -> list[tuple[str, dict[str, str] | None]]:
    """_get をフェイクにし、呼び出し(URL とヘッダー)を記録して返す。"""
    calls: list[tuple[str, dict[str, str] | None]] = []

    def fake_get(url: str, headers: dict[str, str] | None = None) -> FakeResponse:
        calls.append((url, headers))
        return response

    monkeypatch.setattr(http_client, "_get", fake_get)
    return calls


# --- fetch_tree ---


def test_fetch_tree_parses_html(monkeypatch: pytest.MonkeyPatch) -> None:
    response = FakeResponse(content=PAGE)
    calls = _serve(monkeypatch, response)

    tree = http_client.fetch_tree("https://example.com/")
    assert tree.xpath("//img/@src") == ["a.jpg"]
    assert calls == [("https://example.com/", None)]
    assert response.closed


def test_fetch_tree_sets_base_url_to_final_url_after_redirect(monkeypatch: pytest.MonkeyPatch) -> None:
    """リダイレクト後の URL(response.url)が tree の基準 URL になる。"""
    _serve(monkeypatch, FakeResponse(content=PAGE, url="https://example.com/final/"))
    assert http_client.fetch_tree("http://example.com/start").base_url == "https://example.com/final/"


def test_fetch_tree_raises_on_http_error_and_closes(monkeypatch: pytest.MonkeyPatch) -> None:
    response = FakeResponse(status_code=404)
    _serve(monkeypatch, response)
    with pytest.raises(requests.HTTPError):
        http_client.fetch_tree("https://example.com/missing")
    assert response.closed


@pytest.mark.parametrize("body", [b"", b"   \n\t ", b"\xef\xbb\xbf"])
def test_fetch_tree_raises_empty_response_error_for_blank_body(monkeypatch: pytest.MonkeyPatch, body: bytes) -> None:
    _serve(monkeypatch, FakeResponse(content=body))
    with pytest.raises(EmptyResponseError):
        http_client.fetch_tree("https://example.com/")


@pytest.mark.parametrize("content_type", ["image/png", "application/octet-stream", "application/json", "application/pdf"])
def test_fetch_tree_rejects_non_html_content_type(monkeypatch: pytest.MonkeyPatch, content_type: str) -> None:
    _serve(monkeypatch, FakeResponse(content=PAGE, headers={"Content-Type": content_type}))
    with pytest.raises(UnexpectedContentTypeError, match=content_type):
        http_client.fetch_tree("https://example.com/")


@pytest.mark.parametrize(
    "headers",
    [
        {"Content-Type": "text/html"},
        {"Content-Type": "text/html; charset=Shift_JIS"},
        {"Content-Type": "application/xhtml+xml"},
        {"Content-Type": "text/plain"},  # 誤った指定をするサイトがあるため通す
        {"Content-Type": ""},  # 未指定
    ],
)
def test_fetch_tree_accepts_html_like_content_types(monkeypatch: pytest.MonkeyPatch, headers: dict[str, str]) -> None:
    _serve(monkeypatch, FakeResponse(content=PAGE, headers=headers))
    assert http_client.fetch_tree("https://example.com/").xpath("//img/@src") == ["a.jpg"]


def test_fetch_tree_rejects_declared_content_length_over_limit_without_reading(monkeypatch: pytest.MonkeyPatch) -> None:
    http_client.configure(HttpConfig(max_page_bytes=1000))
    response = FakeResponse(content=b"x", headers={"Content-Length": "5000"})
    _serve(monkeypatch, response)
    with pytest.raises(ResponseTooLargeError):
        http_client.fetch_tree("https://example.com/")
    assert response.closed


def test_fetch_tree_stops_reading_when_body_exceeds_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    """Content-Length がない(または偽られた)場合も、読み込み中に上限で止める。"""
    http_client.configure(HttpConfig(max_page_bytes=100))
    consumed: list[int] = []

    def endless() -> Iterator[bytes]:
        for _ in range(1000):
            consumed.append(1)
            yield b"x" * 64

    _serve(monkeypatch, FakeResponse(chunks=endless()))
    with pytest.raises(ResponseTooLargeError):
        http_client.fetch_tree("https://example.com/")
    assert len(consumed) < 10  # 全体(1000回)を読み込んでいない


def test_fetch_tree_accepts_body_exactly_at_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    http_client.configure(HttpConfig(max_page_bytes=len(PAGE)))
    _serve(monkeypatch, FakeResponse(content=PAGE))
    assert http_client.fetch_tree("https://example.com/").xpath("//img/@src") == ["a.jpg"]


# --- fetch_bytes ---


def test_fetch_bytes_returns_body(monkeypatch: pytest.MonkeyPatch) -> None:
    response = FakeResponse(content=b"\x89PNG", headers={"Content-Type": "image/png"})
    calls = _serve(monkeypatch, response)
    assert http_client.fetch_bytes("https://example.com/a.png") == b"\x89PNG"
    assert calls == [("https://example.com/a.png", None)]
    assert response.closed


def _image(content: bytes = b"x") -> FakeResponse:
    """画像の応答(Content-Type: image/png)。FakeResponse の既定は HTML なので、画像取得のテストではこちらを使う。"""
    return FakeResponse(content=content, headers={"Content-Type": "image/png"})


def test_fetch_bytes_sends_referer_when_given(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _serve(monkeypatch, _image())
    http_client.fetch_bytes("https://cdn.example.net/a.png", referer="https://example.com/gallery/")
    assert calls == [("https://cdn.example.net/a.png", {"Referer": "https://example.com/gallery/"})]


def test_fetch_bytes_omits_referer_when_disabled_in_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    http_client.configure(HttpConfig(send_referer=False))
    calls = _serve(monkeypatch, _image())
    http_client.fetch_bytes("https://cdn.example.net/a.png", referer="https://example.com/gallery/")
    assert calls == [("https://cdn.example.net/a.png", None)]


def test_fetch_bytes_raises_on_http_error(monkeypatch: pytest.MonkeyPatch) -> None:
    _serve(monkeypatch, FakeResponse(status_code=403))
    with pytest.raises(requests.HTTPError):
        http_client.fetch_bytes("https://example.com/forbidden.png")


def test_fetch_bytes_enforces_image_size_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    http_client.configure(HttpConfig(max_image_bytes=10))
    _serve(monkeypatch, _image(b"x" * 11))
    with pytest.raises(ResponseTooLargeError):
        http_client.fetch_bytes("https://example.com/big.png")


# --- 画像ではない応答(#42) ---


@pytest.mark.parametrize(
    "content_type",
    [
        "text/html",
        "text/html; charset=utf-8",
        "TEXT/HTML",  # 大文字
        "text/plain",
        "application/json",
        "application/xml",
        "application/xhtml+xml",
        "application/pdf",
        "application/zip",
        "video/mp4",
        "audio/mpeg",
    ],
)
def test_fetch_bytes_rejects_responses_that_are_clearly_not_images(
    monkeypatch: pytest.MonkeyPatch, content_type: str
) -> None:
    response = FakeResponse(content=b"<html>not an image</html>", headers={"Content-Type": content_type})
    _serve(monkeypatch, response)
    with pytest.raises(NotAnImageError, match="画像ではない応答です"):
        http_client.fetch_bytes("https://example.com/File:Example.jpg")
    assert response.closed


def test_not_an_image_error_names_the_content_type_without_parameters(monkeypatch: pytest.MonkeyPatch) -> None:
    _serve(monkeypatch, FakeResponse(content=b"x", headers={"Content-Type": "text/html; charset=UTF-8"}))
    with pytest.raises(NotAnImageError) as excinfo:
        http_client.fetch_bytes("https://example.com/a.jpg")
    assert "text/html" in str(excinfo.value)
    assert "charset" not in str(excinfo.value)


def test_fetch_bytes_does_not_read_the_body_of_a_non_image_response(monkeypatch: pytest.MonkeyPatch) -> None:
    """HTML のページなどを、サイズ上限(既定 30MB)まで読み込まない。本文を1バイトも読まずに止める。"""
    consumed: list[int] = []

    def body() -> Iterator[bytes]:
        for _ in range(1000):
            consumed.append(1)
            yield b"x" * 1024

    _serve(monkeypatch, FakeResponse(chunks=body(), headers={"Content-Type": "text/html"}))
    with pytest.raises(NotAnImageError):
        http_client.fetch_bytes("https://example.com/File:Example.jpg")
    assert consumed == []


@pytest.mark.parametrize(
    "headers",
    [
        {"Content-Type": "image/png"},
        {"Content-Type": "image/jpeg"},
        {"Content-Type": "image/webp"},
        {"Content-Type": "image/gif"},
        {"Content-Type": "image/svg+xml"},  # xml で終わるが画像。SVG は別の方法(include_svg)で扱う
        {"Content-Type": "IMAGE/PNG; charset=binary"},  # 大文字とパラメーター
        {"Content-Type": "application/octet-stream"},  # 汎用のバイナリ。判定は Pillow に任せる
        {"Content-Type": "binary/octet-stream"},
        {"Content-Type": ""},  # 未指定
    ],
)
def test_fetch_bytes_accepts_images_and_ambiguous_types(monkeypatch: pytest.MonkeyPatch, headers: dict[str, str]) -> None:
    _serve(monkeypatch, FakeResponse(content=b"\x89PNG", headers=headers))
    assert http_client.fetch_bytes("https://example.com/a.png") == b"\x89PNG"


def test_fetch_bytes_accepts_a_mislabeled_image_instead_of_rejecting_it(monkeypatch: pytest.MonkeyPatch) -> None:
    """拒否リストにした理由: Content-Type を誤って付けるサーバーの、正しい画像を拒否しない(判定は Pillow に任せる)。"""
    _serve(monkeypatch, FakeResponse(content=b"\x89PNG", headers={"Content-Type": "application/binary"}))
    assert http_client.fetch_bytes("https://example.com/a.png") == b"\x89PNG"


def test_fetch_bytes_checks_status_before_content_type(monkeypatch: pytest.MonkeyPatch) -> None:
    """404 のエラーページ(HTML)は、「画像ではない」ではなく HTTP エラーとして報告する。"""
    _serve(monkeypatch, FakeResponse(status_code=404, content=b"<html>not found</html>"))
    with pytest.raises(requests.HTTPError):
        http_client.fetch_bytes("https://example.com/missing.png")


# --- 設定が通信に反映されること ---


class _FakeSession:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    def get(self, url: str, **kwargs: object) -> FakeResponse:
        self.calls.append({"url": url, **kwargs})
        return FakeResponse(content=PAGE)


def test_get_applies_user_agent_timeout_and_streaming(monkeypatch: pytest.MonkeyPatch) -> None:
    http_client.configure(HttpConfig(user_agent="my-agent/1.0", connect_timeout=3, read_timeout=7))
    session = _FakeSession()
    monkeypatch.setattr(http_client, "_session", lambda: session)

    REAL_GET("https://example.com/", {"Referer": "https://r.example/"})
    assert session.calls == [
        {
            "url": "https://example.com/",
            "headers": {"User-Agent": "my-agent/1.0", "Referer": "https://r.example/"},
            "timeout": (3, 7),
            "stream": True,
        }
    ]


def test_get_verifies_certificates_and_never_disables_verification(monkeypatch: pytest.MonkeyPatch) -> None:
    session = _FakeSession()
    monkeypatch.setattr(http_client, "_session", lambda: session)
    REAL_GET("https://example.com/")
    # verify を指定しない。requests の既定(検証する)に任せ、検証を無効にする経路を作らない
    assert "verify" not in session.calls[0]


def test_requests_reads_REQUESTS_CA_BUNDLE_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """アプリは証明書の設定を持たず、requests が標準で読む環境変数に任せる。そのとおりに効くことを確認する(通信なし)。"""
    monkeypatch.setenv("REQUESTS_CA_BUNDLE", "corp-roots.pem")
    session = requests.Session()
    settings = session.merge_environment_settings("https://example.com/", {}, True, None, None)
    assert settings["verify"] == "corp-roots.pem"

    monkeypatch.delenv("REQUESTS_CA_BUNDLE")
    monkeypatch.delenv("CURL_CA_BUNDLE", raising=False)
    assert session.merge_environment_settings("https://example.com/", {}, True, None, None)["verify"] is True


def test_get_uses_default_user_agent_that_names_the_product() -> None:
    assert http_client.PRODUCT_TOKEN in http_client.DEFAULT_USER_AGENT
    assert http_client.HttpConfig().user_agent == http_client.DEFAULT_USER_AGENT


def test_sessions_are_separate_per_thread() -> None:
    first = http_client._session()
    assert http_client._session() is first  # 同じスレッドでは再利用する

    other: list[object] = []
    thread = threading.Thread(target=lambda: other.append(http_client._session()))
    thread.start()
    thread.join()
    assert other[0] is not first


def test_safe_url_drops_query_and_fragment() -> None:
    assert http_client.safe_url("https://example.com/a/b.jpg") == "https://example.com/a/b.jpg"
    assert http_client.safe_url("https://example.com/a.jpg?token=SECRET&x=1#frag") == "https://example.com/a.jpg?..."
    assert "SECRET" not in http_client.safe_url("https://example.com/a.jpg?token=SECRET")


def test_debug_log_does_not_contain_query_string(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    _serve(monkeypatch, _image())
    with caplog.at_level(logging.DEBUG, logger="scraper.http_client"):
        http_client.fetch_bytes("https://example.com/a.png?token=SECRET")
    assert caplog.records
    assert all("SECRET" not in record.getMessage() for record in caplog.records)
