"""fetch_tree_politely / plugins.fetch_page: robots.txt の確認と、ホストごとの取得間隔(#b)。"""

import logging
from pathlib import Path
import threading

from lxml import html
import pytest

from conftest import FakeResponse
from scraper import http_client, image_scraper, plugins
from scraper.http_client import DisallowedByRobotsError, HttpConfig

PAGE = b"<html><body><img src='a.jpg'></body></html>"


class Clock:
    """時間を進められる偽の時計。sleep が呼ばれると、その分だけ進む。"""

    def __init__(self) -> None:
        self.now = 1000.0
        self.sleeps: list[float] = []

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds

    def advance(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    fake = Clock()
    monkeypatch.setattr(http_client.time, "monotonic", fake.monotonic)
    monkeypatch.setattr(http_client.time, "sleep", fake.sleep)
    return fake


def _serve_site(monkeypatch: pytest.MonkeyPatch, robots: str = "User-agent: *\nAllow: /\n") -> list[str]:
    """robots.txt とページを返す。取得した URL の記録を返す。"""
    fetched: list[str] = []

    def fake_get(url: str, headers: dict[str, str] | None = None) -> FakeResponse:
        fetched.append(url)
        if url.endswith("/robots.txt"):
            return FakeResponse(content=robots, headers={"Content-Type": "text/plain"})
        return FakeResponse(content=PAGE, url=url)

    monkeypatch.setattr(http_client, "_get", fake_get)
    return fetched


# --- robots.txt ---


def test_politely_fetches_a_page_that_robots_allows(monkeypatch: pytest.MonkeyPatch, clock: Clock) -> None:
    _serve_site(monkeypatch)
    tree = http_client.fetch_tree_politely("https://example.com/gallery/1")
    assert tree.xpath("//img/@src") == ["a.jpg"]


def test_politely_refuses_a_page_that_robots_disallows_without_fetching_it(
    monkeypatch: pytest.MonkeyPatch, clock: Clock
) -> None:
    fetched = _serve_site(monkeypatch, "User-agent: *\nDisallow: /private/\n")
    with pytest.raises(DisallowedByRobotsError, match="robots.txt"):
        http_client.fetch_tree_politely("https://example.com/private/1")
    assert fetched == ["https://example.com/robots.txt"]  # ページ自体は取得していない
    assert clock.sleeps == []  # 取得しないので、待ちもしない


def test_politely_does_not_leak_the_query_string_in_the_error(monkeypatch: pytest.MonkeyPatch, clock: Clock) -> None:
    _serve_site(monkeypatch, "User-agent: *\nDisallow: /\n")
    with pytest.raises(DisallowedByRobotsError) as excinfo:
        http_client.fetch_tree_politely("https://example.com/p?token=SECRET")
    assert "SECRET" not in str(excinfo.value)


def test_politely_refuses_when_robots_cannot_be_fetched_per_rfc_9309(monkeypatch: pytest.MonkeyPatch, clock: Clock) -> None:
    """robots.txt がサーバーエラー(5xx)のときは、全体を拒否として扱う(RFC 9309)。"""
    fetched: list[str] = []

    def fake_get(url: str, headers: dict[str, str] | None = None) -> FakeResponse:
        fetched.append(url)
        return FakeResponse(status_code=503)

    monkeypatch.setattr(http_client, "_get", fake_get)
    with pytest.raises(DisallowedByRobotsError):
        http_client.fetch_tree_politely("https://example.com/page")
    assert fetched == ["https://example.com/robots.txt"]


# --- 取得間隔 ---


def test_first_fetch_from_a_host_does_not_wait(monkeypatch: pytest.MonkeyPatch, clock: Clock) -> None:
    _serve_site(monkeypatch)
    http_client.fetch_tree_politely("https://example.com/1")
    assert clock.sleeps == []


def test_consecutive_fetches_from_the_same_host_wait_for_the_configured_interval(
    monkeypatch: pytest.MonkeyPatch, clock: Clock
) -> None:
    http_client.configure(HttpConfig(page_interval_sec=2.0))
    _serve_site(monkeypatch)
    http_client.fetch_tree_politely("https://example.com/1")
    http_client.fetch_tree_politely("https://example.com/2")
    http_client.fetch_tree_politely("https://example.com/3")
    assert clock.sleeps == [2.0, 2.0]


def test_crawl_delay_larger_than_the_configured_interval_wins(monkeypatch: pytest.MonkeyPatch, clock: Clock) -> None:
    http_client.configure(HttpConfig(page_interval_sec=1.0))
    _serve_site(monkeypatch, "User-agent: *\nCrawl-delay: 5\n")
    http_client.fetch_tree_politely("https://example.com/1")
    http_client.fetch_tree_politely("https://example.com/2")
    assert clock.sleeps == [5.0]


def test_configured_interval_larger_than_crawl_delay_wins(monkeypatch: pytest.MonkeyPatch, clock: Clock) -> None:
    http_client.configure(HttpConfig(page_interval_sec=4.0))
    _serve_site(monkeypatch, "User-agent: *\nCrawl-delay: 2\n")
    http_client.fetch_tree_politely("https://example.com/1")
    http_client.fetch_tree_politely("https://example.com/2")
    assert clock.sleeps == [4.0]


def test_time_already_elapsed_is_subtracted_from_the_wait(monkeypatch: pytest.MonkeyPatch, clock: Clock) -> None:
    """前回の取得から、すでに時間がたっていれば、その分は待たない。"""
    http_client.configure(HttpConfig(page_interval_sec=5.0))
    _serve_site(monkeypatch)
    http_client.fetch_tree_politely("https://example.com/1")
    clock.advance(3.0)  # 3 秒たった
    http_client.fetch_tree_politely("https://example.com/2")
    assert clock.sleeps == [2.0]  # 残りの 2 秒だけ待つ


def test_no_wait_when_the_interval_has_already_passed(monkeypatch: pytest.MonkeyPatch, clock: Clock) -> None:
    http_client.configure(HttpConfig(page_interval_sec=1.0))
    _serve_site(monkeypatch)
    http_client.fetch_tree_politely("https://example.com/1")
    clock.advance(10.0)
    http_client.fetch_tree_politely("https://example.com/2")
    assert clock.sleeps == []


def test_different_hosts_do_not_wait_for_each_other(monkeypatch: pytest.MonkeyPatch, clock: Clock) -> None:
    http_client.configure(HttpConfig(page_interval_sec=5.0))
    _serve_site(monkeypatch)
    http_client.fetch_tree_politely("https://a.example.com/1")
    http_client.fetch_tree_politely("https://b.example.com/1")
    http_client.fetch_tree_politely("https://c.example.com/1")
    assert clock.sleeps == []


def test_zero_interval_never_waits(monkeypatch: pytest.MonkeyPatch, clock: Clock) -> None:
    http_client.configure(HttpConfig(page_interval_sec=0.0))
    _serve_site(monkeypatch)
    for number in range(4):
        http_client.fetch_tree_politely(f"https://example.com/{number}")
    assert clock.sleeps == []


def test_a_refused_page_does_not_consume_the_hosts_wait_slot(monkeypatch: pytest.MonkeyPatch, clock: Clock) -> None:
    """不許可で取得しなかったページが、次の許可されたページの待ちを増やさない。"""
    http_client.configure(HttpConfig(page_interval_sec=5.0))
    _serve_site(monkeypatch, "User-agent: *\nDisallow: /private/\n")
    http_client.fetch_tree_politely("https://example.com/ok/1")
    with pytest.raises(DisallowedByRobotsError):
        http_client.fetch_tree_politely("https://example.com/private/1")
    clock.advance(5.0)
    http_client.fetch_tree_politely("https://example.com/ok/2")
    assert clock.sleeps == []


def test_host_throttle_table_is_bounded(monkeypatch: pytest.MonkeyPatch, clock: Clock) -> None:
    monkeypatch.setattr(http_client, "_HOST_THROTTLE_MAX_ENTRIES", 3)
    _serve_site(monkeypatch)
    for number in range(10):
        http_client.fetch_tree_politely(f"https://host{number}.example.com/")
    assert len(http_client._host_next_allowed) == 3
    assert "host9.example.com" in http_client._host_next_allowed  # 新しいものが残る


def test_concurrent_fetches_from_one_host_are_spaced_not_simultaneous(monkeypatch: pytest.MonkeyPatch) -> None:
    """複数のスレッドが同じホストを同時に呼んでも、取得できる時刻を先に確保するため、間隔が空く。"""
    http_client.configure(HttpConfig(page_interval_sec=3.0))
    _serve_site(monkeypatch)
    slots: list[float] = []
    lock = threading.Lock()
    original = http_client._wait_for_host

    def spy(url: str) -> float:
        wait = original(url)
        with lock:
            slots.append(wait)
        return wait

    monkeypatch.setattr(http_client, "_wait_for_host", spy)
    # 実際には待たない(テストを速くする)。待つべき秒数は、返り値で検証する
    monkeypatch.setattr(http_client.time, "sleep", lambda seconds: None)

    threads = [threading.Thread(target=lambda: http_client.fetch_tree_politely("https://example.com/x")) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    # 1番目は待たず、2番目以降は 3 秒ずつずれた時刻に割り当てられる(同じ時刻の取得はない)
    assert sorted(round(wait) for wait in slots) == [0, 3, 6, 9]


# --- プラグインから使う ---


def test_plugins_fetch_page_is_the_polite_fetch(monkeypatch: pytest.MonkeyPatch, clock: Clock) -> None:
    http_client.configure(HttpConfig(page_interval_sec=2.0))
    fetched = _serve_site(monkeypatch, "User-agent: *\nDisallow: /private/\n")
    assert plugins.fetch_page("https://example.com/ok").xpath("//img/@src") == ["a.jpg"]
    with pytest.raises(DisallowedByRobotsError):
        plugins.fetch_page("https://example.com/private/1")
    assert "https://example.com/private/1" not in fetched


def test_a_plugin_using_fetch_page_on_a_disallowed_page_falls_back_to_normal_collection(
    monkeypatch: pytest.MonkeyPatch, clock: Clock, caplog: pytest.LogCaptureFixture, tmp_path: Path
) -> None:
    """不許可のページを fetch_page で取得しようとしたプラグインは、警告ログを出して通常の収集に戻る。"""
    _serve_site(monkeypatch, "User-agent: *\nDisallow: /private/\n")
    plugin_dir = tmp_path / "plugins"
    plugin_dir.mkdir()
    (plugin_dir / "site.py").write_text(
        "from scraper.plugins import fetch_page\n"
        "def collect(url, tree, *, include_svg=False):\n"
        "    extra = fetch_page('https://example.com/private/gallery')\n"
        "    return extra.xpath('//img/@src')\n",
        encoding="utf-8",
    )
    assert plugins.load_plugins(plugin_dir) == 1

    page = html.fromstring("<html><body><img src='normal.jpg'></body></html>")
    with caplog.at_level(logging.WARNING, logger="scraper.plugins"):
        result = plugins.run_fallback_collectors("https://example.com/", page)
    assert result is None  # プラグインは失敗。通常の収集に戻る
    assert any("プラグイン" in record.getMessage() for record in caplog.records)

    monkeypatch.setattr(image_scraper, "fetch_tree", lambda url: page)
    assert image_scraper.SurDeep_imgthread("https://example.com/") == ["https://example.com/normal.jpg"]
