"""robots.txt の扱い(RFC 9309): 4xx は全許可、5xx と接続不能は全拒否。TTL 付きでキャッシュする。"""

import pytest
import requests

from conftest import FakeResponse
from scraper import http_client

ORIGIN = "https://example.com"


def _serve_robots(monkeypatch: pytest.MonkeyPatch, response: FakeResponse | Exception) -> list[str]:
    calls: list[str] = []

    def fake_get(url: str, headers: dict[str, str] | None = None) -> FakeResponse:
        calls.append(url)
        if isinstance(response, Exception):
            raise response
        return response

    monkeypatch.setattr(http_client, "_get", fake_get)
    return calls


def _robots(text: str) -> FakeResponse:
    return FakeResponse(content=text, headers={"Content-Type": "text/plain"})


def test_disallow_rule_is_applied_and_cached_per_origin(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _serve_robots(monkeypatch, _robots("User-agent: *\nDisallow: /private/"))
    assert not http_client.is_allowed_by_robots(f"{ORIGIN}/private/a.html")
    assert http_client.is_allowed_by_robots(f"{ORIGIN}/public/a.html")
    assert calls == [f"{ORIGIN}/robots.txt"]  # オリジンごとに1回だけ取得


def test_rules_for_the_product_name_take_precedence_over_wildcard(monkeypatch: pytest.MonkeyPatch) -> None:
    text = "User-agent: img-harvest-ui\nDisallow: /\n\nUser-agent: *\nAllow: /\n"
    _serve_robots(monkeypatch, _robots(text))
    # User-Agent ヘッダーの全文ではなく、製品名で照合される(全文だと "mozilla" になり一致しない)
    assert not http_client.is_allowed_by_robots(f"{ORIGIN}/a.html")


def test_rules_for_other_bots_do_not_apply(monkeypatch: pytest.MonkeyPatch) -> None:
    _serve_robots(monkeypatch, _robots("User-agent: Googlebot\nDisallow: /\n"))
    assert http_client.is_allowed_by_robots(f"{ORIGIN}/a.html")


@pytest.mark.parametrize("status", [400, 401, 403, 404, 410, 429])
def test_4xx_means_allow_all(monkeypatch: pytest.MonkeyPatch, status: int) -> None:
    _serve_robots(monkeypatch, FakeResponse(status_code=status))
    assert http_client.is_allowed_by_robots(f"{ORIGIN}/anything")


@pytest.mark.parametrize("status", [500, 502, 503])
def test_5xx_means_disallow_all(monkeypatch: pytest.MonkeyPatch, status: int) -> None:
    _serve_robots(monkeypatch, FakeResponse(status_code=status))
    assert not http_client.is_allowed_by_robots(f"{ORIGIN}/anything")


@pytest.mark.parametrize(
    "error",
    [requests.ConnectionError("down"), requests.Timeout("slow"), requests.TooManyRedirects("loop")],
    ids=["connection", "timeout", "redirect-loop"],
)
def test_unreachable_means_disallow_all(monkeypatch: pytest.MonkeyPatch, error: Exception) -> None:
    _serve_robots(monkeypatch, error)
    assert not http_client.is_allowed_by_robots(f"{ORIGIN}/anything")


def test_empty_robots_file_allows_all(monkeypatch: pytest.MonkeyPatch) -> None:
    _serve_robots(monkeypatch, _robots(""))
    assert http_client.is_allowed_by_robots(f"{ORIGIN}/anything")


def test_wildcard_and_end_anchor_rules_are_applied_through_the_fetch_path(monkeypatch: pytest.MonkeyPatch) -> None:
    # #48: 標準ライブラリの RobotFileParser は `$` と `*` を解釈せず、トップページを拒否していた
    text = "User-agent: *\nAllow: /$\nAllow: /images\nDisallow: /\nDisallow: /images/*.pdf$\n"
    _serve_robots(monkeypatch, _robots(text))
    assert http_client.is_allowed_by_robots(f"{ORIGIN}/")
    assert http_client.is_allowed_by_robots(f"{ORIGIN}/images/a.png")
    assert not http_client.is_allowed_by_robots(f"{ORIGIN}/other")
    assert not http_client.is_allowed_by_robots(f"{ORIGIN}/images/a.pdf")  # 長い方の規則(Disallow)が勝つ


def test_robots_larger_than_limit_is_truncated_not_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    body = "User-agent: *\nDisallow: /private/\n" + "# padding\n" * 100_000  # 約 1MB
    _serve_robots(monkeypatch, _robots(body))
    assert not http_client.is_allowed_by_robots(f"{ORIGIN}/private/a")
    assert http_client.is_allowed_by_robots(f"{ORIGIN}/public/a")


def test_failure_result_is_cached_for_a_short_time_then_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    now = [1000.0]
    monkeypatch.setattr(http_client.time, "monotonic", lambda: now[0])

    calls = _serve_robots(monkeypatch, requests.ConnectionError("down"))
    assert not http_client.is_allowed_by_robots(f"{ORIGIN}/a")
    assert not http_client.is_allowed_by_robots(f"{ORIGIN}/b")
    assert len(calls) == 1  # 失敗した結果も、短い期間は使い回す

    now[0] += http_client._ROBOTS_FAILURE_TTL_SEC + 1
    calls = _serve_robots(monkeypatch, _robots("User-agent: *\nAllow: /\n"))
    assert http_client.is_allowed_by_robots(f"{ORIGIN}/a")  # 回復後は、再取得して許可される
    assert len(calls) == 1


def test_success_result_expires_after_ttl(monkeypatch: pytest.MonkeyPatch) -> None:
    now = [1000.0]
    monkeypatch.setattr(http_client.time, "monotonic", lambda: now[0])
    calls = _serve_robots(monkeypatch, _robots("User-agent: *\nAllow: /\n"))

    http_client.is_allowed_by_robots(f"{ORIGIN}/a")
    now[0] += http_client._ROBOTS_TTL_SEC - 1
    http_client.is_allowed_by_robots(f"{ORIGIN}/a")
    assert len(calls) == 1

    now[0] += 2
    http_client.is_allowed_by_robots(f"{ORIGIN}/a")
    assert len(calls) == 2


def test_cache_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(http_client, "_ROBOTS_MAX_ENTRIES", 3)
    _serve_robots(monkeypatch, _robots("User-agent: *\nAllow: /\n"))
    for index in range(10):
        http_client.is_allowed_by_robots(f"https://host{index}.example.com/a")
    assert len(http_client._robots_cache) == 3
    assert "https://host9.example.com" in http_client._robots_cache  # 新しいものが残る
    assert "https://host0.example.com" not in http_client._robots_cache


def test_different_origins_are_fetched_separately(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _serve_robots(monkeypatch, _robots("User-agent: *\nAllow: /\n"))
    http_client.is_allowed_by_robots("https://a.example.com/x")
    http_client.is_allowed_by_robots("http://a.example.com/x")  # スキームが違えば別オリジン
    http_client.is_allowed_by_robots("https://b.example.com/x")
    assert calls == [
        "https://a.example.com/robots.txt",
        "http://a.example.com/robots.txt",
        "https://b.example.com/robots.txt",
    ]


# --- Crawl-delay ---


def test_crawl_delay_is_returned_in_seconds(monkeypatch: pytest.MonkeyPatch) -> None:
    _serve_robots(monkeypatch, _robots("User-agent: *\nCrawl-delay: 5\n"))
    assert http_client.crawl_delay_for(f"{ORIGIN}/a") == 5.0


def test_crawl_delay_for_product_name_takes_precedence(monkeypatch: pytest.MonkeyPatch) -> None:
    _serve_robots(monkeypatch, _robots("User-agent: img-harvest-ui\nCrawl-delay: 9\n\nUser-agent: *\nCrawl-delay: 2\n"))
    assert http_client.crawl_delay_for(f"{ORIGIN}/a") == 9.0


def test_crawl_delay_is_none_when_not_specified(monkeypatch: pytest.MonkeyPatch) -> None:
    _serve_robots(monkeypatch, _robots("User-agent: *\nDisallow: /x\n"))
    assert http_client.crawl_delay_for(f"{ORIGIN}/a") is None


def test_crawl_delay_is_none_without_robots(monkeypatch: pytest.MonkeyPatch) -> None:
    _serve_robots(monkeypatch, FakeResponse(status_code=404))
    assert http_client.crawl_delay_for(f"{ORIGIN}/a") is None
