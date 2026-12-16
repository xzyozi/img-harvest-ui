"""テスト共通の準備。

- 通信は、テストごとに必ずフェイクへ差し替える。差し替えていないテストが実ネットワークへ出ようとしたら失敗させる
- 通信設定と robots.txt のキャッシュは、テストごとに初期化する
"""

from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any, cast

import pytest
import requests

from scraper import http_client, plugins


class FakeResponse:
    """requests.Response の代わり。http_client が使う範囲だけを実装している。"""

    def __init__(
        self,
        status_code: int = 200,
        content: bytes | str = b"",
        url: str = "https://example.com/",
        headers: dict[str, str] | None = None,
        chunks: Iterable[bytes] | None = None,
    ) -> None:
        self.status_code = status_code
        self.content = content.encode() if isinstance(content, str) else content
        self.url = url
        self.headers = {"Content-Type": "text/html; charset=utf-8", **(headers or {})}
        self._chunks = chunks  # 遅延評価のまま保持する(どこまで読まれたかを検証できるように)
        self.closed = False

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code}", response=cast(Any, self))

    def iter_content(self, chunk_size: int = 1) -> Iterator[bytes]:
        if self._chunks is not None:
            yield from self._chunks
            return
        for start in range(0, len(self.content), chunk_size):
            yield self.content[start : start + chunk_size]

    def close(self) -> None:
        self.closed = True


@pytest.fixture(autouse=True)
def _isolate_http(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[None]:
    def blocked(url: str, headers: dict[str, str] | None = None) -> FakeResponse:
        raise AssertionError(f"テスト中に実ネットワークへアクセスしようとした: {url}")

    monkeypatch.setattr(http_client, "_get", blocked)
    monkeypatch.setattr(http_client, "_robots_cache", {})
    monkeypatch.setattr(http_client, "_host_next_allowed", {})
    monkeypatch.setattr(plugins, "DEFAULT_PLUGIN_DIR", tmp_path / "no_plugins")
    plugins.clear_fallback_collectors()
    http_client.configure(http_client.HttpConfig())
    yield
    plugins.clear_fallback_collectors()
    http_client.configure(http_client.HttpConfig())
