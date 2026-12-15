import pytest
import requests

from scraper import http_client


class _Response:
    def __init__(self, status_code: int, content: bytes = b"") -> None:
        self.status_code = status_code
        self.content = content

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))


def test_fetch_bytes_returns_body_with_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, object] = {}

    def fake_get(url: str, timeout: float) -> _Response:
        seen.update(url=url, timeout=timeout)
        return _Response(200, b"\x89PNG")

    monkeypatch.setattr(http_client._session, "get", fake_get)
    assert http_client.fetch_bytes("https://example.com/a.png") == b"\x89PNG"
    assert seen == {"url": "https://example.com/a.png", "timeout": http_client.DEFAULT_TIMEOUT}


def test_fetch_bytes_raises_on_http_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(http_client._session, "get", lambda url, timeout: _Response(404))
    with pytest.raises(requests.HTTPError):
        http_client.fetch_bytes("https://example.com/missing.png")
