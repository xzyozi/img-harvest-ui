import pytest
import requests

from scraper import http_client


class _FakeResponse:
    def __init__(
        self, status_code: int = 200, content: bytes = b"", text: str = "", url: str = "https://example.com/"
    ) -> None:
        self.status_code = status_code
        self.content = content
        self.text = text
        self.url = url  # リダイレクト後の URL

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code}")


def test_fetch_tree_parses_html(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, object] = {}

    def fake_get(url: str, timeout: float) -> _FakeResponse:
        seen["url"] = url
        seen["timeout"] = timeout
        return _FakeResponse(content=b'<html><body><img src="a.jpg"></body></html>')

    monkeypatch.setattr(http_client._session, "get", fake_get)
    tree = http_client.fetch_tree("https://example.com/")
    assert tree.xpath("//img/@src") == ["a.jpg"]
    assert seen == {"url": "https://example.com/", "timeout": http_client.DEFAULT_TIMEOUT}


def test_fetch_tree_sets_base_url_to_final_url_after_redirect(monkeypatch: pytest.MonkeyPatch) -> None:
    """リダイレクト後の URL(response.url)が tree の基準 URL になる。"""
    response = _FakeResponse(content=b"<html><body><img src='x.jpg'></body></html>", url="https://example.com/final/")
    monkeypatch.setattr(http_client._session, "get", lambda url, timeout: response)

    tree = http_client.fetch_tree("http://example.com/start")
    assert tree.base_url == "https://example.com/final/"


def test_fetch_tree_raises_on_http_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(http_client._session, "get", lambda url, timeout: _FakeResponse(status_code=404))
    with pytest.raises(requests.HTTPError):
        http_client.fetch_tree("https://example.com/missing")


def test_robots_disallow_rule_is_applied_and_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(http_client, "_robots_cache", {})
    calls: list[str] = []

    def fake_get(url: str, timeout: float) -> _FakeResponse:
        calls.append(url)
        return _FakeResponse(status_code=200, text="User-agent: *\nDisallow: /private/")

    monkeypatch.setattr(http_client._session, "get", fake_get)
    assert not http_client.is_allowed_by_robots("https://example.com/private/a.html")
    assert http_client.is_allowed_by_robots("https://example.com/public/a.html")
    assert calls == ["https://example.com/robots.txt"]  # オリジンごとに1回だけ取得


def test_robots_missing_file_allows_all(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(http_client, "_robots_cache", {})
    monkeypatch.setattr(http_client._session, "get", lambda url, timeout: _FakeResponse(status_code=404))
    assert http_client.is_allowed_by_robots("https://example.com/anything")


def test_robots_network_error_allows_all(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(http_client, "_robots_cache", {})

    def raise_error(url: str, timeout: float) -> _FakeResponse:
        raise requests.ConnectionError("down")

    monkeypatch.setattr(http_client._session, "get", raise_error)
    assert http_client.is_allowed_by_robots("https://example.com/anything")
