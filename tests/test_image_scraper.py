from collections.abc import Callable, Mapping
import logging

from lxml import html
import pytest
import requests

from conftest import FakeResponse
from scraper import http_client, image_scraper, plugins
from scraper.http_client import DisallowedByRobotsError, EmptyResponseError

PAGE_URL = "https://example.com/dir/page.html"


@pytest.fixture(autouse=True)
def _robots_allow_all_without_delay(monkeypatch: pytest.MonkeyPatch) -> None:
    """既定では robots.txt を許可・待機指定なしとする。robots のテストは個別に上書きする。"""
    monkeypatch.setattr(image_scraper, "is_allowed_by_robots", lambda url: True)
    monkeypatch.setattr(image_scraper, "crawl_delay_for", lambda url: None)


def _interval() -> float:
    return http_client.get_config().page_interval_sec


PAGE_HTML = """
<html><body>
  <img src="top.jpg">
  <img src="//cdn.example.net/protocol.png">
  <img src="top.jpg">
  <img data-src="/lazy/slide1.webp">
  <p><img src="/p/inside_p.gif"></p>
  <a href="/full/big1.JPG?w=800"><img src="thumb1.jpg"></a>
  <a href="/about.html">about</a>
  <a href="https://other.example.org/big2.png">link</a>
</body></html>
"""


@pytest.fixture
def tree() -> html.HtmlElement:
    return html.fromstring(PAGE_HTML)


def test_img_web_surface_list_resolves_and_dedupes(tree: html.HtmlElement) -> None:
    assert image_scraper.img_web_surfaceList(PAGE_URL, tree) == [
        "https://example.com/dir/top.jpg",
        "https://cdn.example.net/protocol.png",
        "https://example.com/p/inside_p.gif",
        "https://example.com/dir/thumb1.jpg",
    ]


def test_img_web_ahref_src_keeps_only_image_links(tree: html.HtmlElement) -> None:
    assert image_scraper.img_web_AHREFsrc(PAGE_URL, tree) == [
        "https://example.com/full/big1.JPG?w=800",
        "https://other.example.org/big2.png",
    ]


def test_img_web_aimgsrc_only_images_inside_anchor(tree: html.HtmlElement) -> None:
    assert image_scraper.img_web_Aimgsrc(PAGE_URL, tree) == ["https://example.com/dir/thumb1.jpg"]


def test_web_p_imgsrc_only_images_inside_paragraph(tree: html.HtmlElement) -> None:
    assert image_scraper.web_P_imgsrc(PAGE_URL, tree) == ["https://example.com/p/inside_p.gif"]


def test_deta_slider_resolves_data_src_to_absolute_url(tree: html.HtmlElement) -> None:
    assert image_scraper.detaSlider(PAGE_URL, tree) == ["https://example.com/lazy/slide1.webp"]


@pytest.mark.parametrize(
    "func",
    [
        image_scraper.img_web_surfaceList,
        image_scraper.img_web_AHREFsrc,
        image_scraper.img_web_Aimgsrc,
        image_scraper.web_P_imgsrc,
        image_scraper.detaSlider,
    ],
)
def test_extractors_return_empty_list_for_page_without_images(
    func: Callable[[str, html.HtmlElement | None], list[str]],
) -> None:
    empty = html.fromstring("<html><body><p>no images</p></body></html>")
    assert func(PAGE_URL, empty) == []


def test_extractor_fetches_page_when_tree_not_given(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    def fake_fetch(url: str) -> html.HtmlElement:
        calls.append(url)
        return html.fromstring(PAGE_HTML)

    monkeypatch.setattr(image_scraper, "fetch_tree", fake_fetch)
    assert image_scraper.web_P_imgsrc(PAGE_URL) == ["https://example.com/p/inside_p.gif"]
    assert calls == [PAGE_URL]


def test_sur_deep_imgthread_fetches_once_and_merges_in_fixed_order(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    def fake_fetch(url: str) -> html.HtmlElement:
        calls.append(url)
        return html.fromstring(PAGE_HTML)

    monkeypatch.setattr(image_scraper, "fetch_tree", fake_fetch)

    assert image_scraper.SurDeep_imgthread(PAGE_URL) == [
        # img_web_surfaceList
        "https://example.com/dir/top.jpg",
        "https://cdn.example.net/protocol.png",
        "https://example.com/p/inside_p.gif",
        "https://example.com/dir/thumb1.jpg",
        # img_web_AHREFsrc
        "https://example.com/full/big1.JPG?w=800",
        "https://other.example.org/big2.png",
        # img_web_Aimgsrc / web_P_imgsrc は既出のため追加されない
        # detaSlider
        "https://example.com/lazy/slide1.webp",
    ]
    assert calls == [PAGE_URL]  # ページ取得は1回だけ


def test_img_webs_srclist_merges_pages_and_waits_between_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    pages = {
        "https://a.example.com/": '<html><body><img src="1.jpg"><img src="2.jpg"></body></html>',
        "https://b.example.com/": '<html><body><img src="2.jpg"><img src="/3.jpg"></body></html>',
    }
    sleeps: list[float] = []
    monkeypatch.setattr(image_scraper, "fetch_tree", lambda url: html.fromstring(pages[url]))
    monkeypatch.setattr(image_scraper.time, "sleep", sleeps.append)

    assert image_scraper.img_webS_srcList(list(pages)) == [
        "https://a.example.com/1.jpg",
        "https://a.example.com/2.jpg",
        "https://b.example.com/2.jpg",
        "https://b.example.com/3.jpg",
    ]
    assert sleeps == [_interval()]  # 2ページなら、ページ間の1回だけ(最後のページの後は待たない)


def test_img_webs_srclist_waits_between_fetches_but_not_before_first_or_after_last(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[str] = []

    def fake_fetch(url: str) -> html.HtmlElement:
        events.append(f"fetch {url}")
        return html.fromstring("<html><body></body></html>")

    monkeypatch.setattr(image_scraper, "fetch_tree", fake_fetch)
    monkeypatch.setattr(image_scraper.time, "sleep", lambda sec: events.append("sleep"))

    image_scraper.img_webS_srcList(["a", "b", "c"])
    assert events == ["fetch a", "sleep", "fetch b", "sleep", "fetch c"]


def test_img_webs_srclist_does_not_wait_for_a_single_url(monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []
    monkeypatch.setattr(image_scraper, "fetch_tree", lambda url: html.fromstring("<html><body></body></html>"))
    monkeypatch.setattr(image_scraper.time, "sleep", sleeps.append)

    image_scraper.img_webS_srcList(["https://a.example.com/"])
    assert sleeps == []


# --- 空の src / href(#14) ---

BLANK_SRC_HTML = """
<html><body>
  <img src="">
  <img src="   ">
  <img src="#">
  <img src="ok.jpg">
  <img data-src="">
  <img data-src="  ">
  <img data-src="/lazy/ok.webp">
  <p><img src=""><img src="in_p.png"></p>
  <a href=""><img src=""></a>
  <a href="#top">top</a>
  <a href="/full/ok.jpg">full</a>
</body></html>
"""

PAGE_URLS = {PAGE_URL, "https://example.com/dir/page.html#top"}


@pytest.fixture
def blank_tree() -> html.HtmlElement:
    return html.fromstring(BLANK_SRC_HTML)


@pytest.mark.parametrize(
    ("func", "expected"),
    [
        (image_scraper.img_web_surfaceList, ["https://example.com/dir/ok.jpg", "https://example.com/dir/in_p.png"]),
        (image_scraper.img_web_AHREFsrc, ["https://example.com/full/ok.jpg"]),
        (image_scraper.img_web_Aimgsrc, []),
        (image_scraper.web_P_imgsrc, ["https://example.com/dir/in_p.png"]),
        (image_scraper.detaSlider, ["https://example.com/lazy/ok.webp"]),
    ],
)
def test_extractors_skip_blank_src_and_never_return_the_page_itself(
    blank_tree: html.HtmlElement,
    func: Callable[[str, html.HtmlElement | None], list[str]],
    expected: list[str],
) -> None:
    result = func(PAGE_URL, blank_tree)
    assert result == expected
    assert not PAGE_URLS & set(result)


def test_sur_deep_imgthread_skips_blank_src(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(image_scraper, "fetch_tree", lambda url: html.fromstring(BLANK_SRC_HTML))
    result = image_scraper.SurDeep_imgthread(PAGE_URL)

    assert not PAGE_URLS & set(result)
    assert "" not in result
    assert result == [
        "https://example.com/dir/ok.jpg",
        "https://example.com/dir/in_p.png",
        "https://example.com/full/ok.jpg",
        "https://example.com/lazy/ok.webp",
    ]


def test_img_webs_srclist_skips_blank_src(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(image_scraper, "fetch_tree", lambda url: html.fromstring(BLANK_SRC_HTML))
    monkeypatch.setattr(image_scraper.time, "sleep", lambda sec: None)

    result = image_scraper.img_webS_srcList([PAGE_URL])
    assert not PAGE_URLS & set(result)
    assert result == ["https://example.com/dir/ok.jpg", "https://example.com/dir/in_p.png"]


# --- 取得失敗(#15) ---


def _fetch_with_failures(
    pages: dict[str, str], failures: Mapping[str, Exception]
) -> Callable[[str], html.HtmlElement]:
    def fake_fetch(url: str) -> html.HtmlElement:
        if url in failures:
            raise failures[url]
        return html.fromstring(pages[url])

    return fake_fetch


def _http_error(status: int) -> requests.HTTPError:
    response = requests.Response()
    response.status_code = status
    return requests.HTTPError(response=response)


@pytest.mark.parametrize(
    "error",
    [
        _http_error(404),
        _http_error(503),
        requests.Timeout("timeout"),
        requests.ConnectionError("down"),
        EmptyResponseError("応答の本文が空です"),
    ],
    ids=["404", "503", "timeout", "connection", "empty-body"],
)
def test_img_webs_srclist_skips_failed_url_and_keeps_others(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, error: Exception
) -> None:
    pages = {
        "https://a.example.com/": '<html><body><img src="1.jpg"></body></html>',
        "https://c.example.com/": '<html><body><img src="3.jpg"></body></html>',
    }
    failing = "https://b.example.com/"
    monkeypatch.setattr(image_scraper, "fetch_tree", _fetch_with_failures(pages, {failing: error}))
    sleeps: list[float] = []
    monkeypatch.setattr(image_scraper.time, "sleep", sleeps.append)

    with caplog.at_level(logging.WARNING, logger="scraper.image_scraper"):
        result = image_scraper.img_webS_srcList(["https://a.example.com/", failing, "https://c.example.com/"])

    assert result == ["https://a.example.com/1.jpg", "https://c.example.com/3.jpg"]
    assert any(failing in record.getMessage() for record in caplog.records)  # 失敗した URL がログに残る
    assert len(sleeps) == 2  # 3件の間の2回。失敗した URL があっても、待機は続ける


def test_img_webs_srclist_keeps_results_collected_before_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    """失敗が先頭でも末尾でも、それ以外の結果は失われない。"""
    pages = {"https://a.example.com/": '<html><body><img src="1.jpg"></body></html>'}
    failing = "https://z.example.com/"
    monkeypatch.setattr(image_scraper, "fetch_tree", _fetch_with_failures(pages, {failing: requests.Timeout()}))
    monkeypatch.setattr(image_scraper.time, "sleep", lambda sec: None)

    assert image_scraper.img_webS_srcList([failing, "https://a.example.com/", failing]) == [
        "https://a.example.com/1.jpg"
    ]


def test_img_webs_srclist_raises_first_error_when_all_urls_fail(monkeypatch: pytest.MonkeyPatch) -> None:
    first, second = _http_error(404), requests.Timeout("timeout")
    failures = {"https://a.example.com/": first, "https://b.example.com/": second}
    monkeypatch.setattr(image_scraper, "fetch_tree", _fetch_with_failures({}, failures))
    monkeypatch.setattr(image_scraper.time, "sleep", lambda sec: None)

    with pytest.raises(requests.HTTPError) as excinfo:
        image_scraper.img_webS_srcList(list(failures))
    assert excinfo.value is first


def test_img_webs_srclist_with_no_urls_returns_empty_list(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(image_scraper, "fetch_tree", _fetch_with_failures({}, {}))
    assert image_scraper.img_webS_srcList([]) == []


def test_img_webs_srclist_returns_empty_list_when_page_has_no_images(monkeypatch: pytest.MonkeyPatch) -> None:
    """取得できて画像が0件の場合は、失敗ではなく空リストを返す。"""
    pages = {"https://a.example.com/": "<html><body><p>none</p></body></html>"}
    monkeypatch.setattr(image_scraper, "fetch_tree", _fetch_with_failures(pages, {}))
    monkeypatch.setattr(image_scraper.time, "sleep", lambda sec: None)

    assert image_scraper.img_webS_srcList(["https://a.example.com/"]) == []


# --- robots.txt と待機(#10) ---


def _two_pages(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    pages = {
        "https://a.example.com/": '<html><body><img src="1.jpg"></body></html>',
        "https://b.example.com/": '<html><body><img src="2.jpg"></body></html>',
    }
    monkeypatch.setattr(image_scraper, "fetch_tree", lambda url: html.fromstring(pages[url]))
    return list(pages)


def test_img_webs_srclist_skips_urls_disallowed_by_robots(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    urls = _two_pages(monkeypatch)
    fetched: list[str] = []

    def recording_fetch(url: str) -> html.HtmlElement:
        fetched.append(url)
        return html.fromstring("<html></html>")

    monkeypatch.setattr(image_scraper, "fetch_tree", recording_fetch)
    monkeypatch.setattr(image_scraper, "is_allowed_by_robots", lambda url: "b.example.com" not in url)
    monkeypatch.setattr(image_scraper.time, "sleep", lambda sec: None)

    with caplog.at_level(logging.WARNING, logger="scraper.image_scraper"):
        image_scraper.img_webS_srcList(urls)

    assert fetched == ["https://a.example.com/"]  # 許可されていない URL は取得しない
    assert any("robots.txt" in record.getMessage() and "b.example.com" in record.getMessage() for record in caplog.records)


def test_img_webs_srclist_raises_when_every_url_is_disallowed(monkeypatch: pytest.MonkeyPatch) -> None:
    urls = _two_pages(monkeypatch)
    monkeypatch.setattr(image_scraper, "is_allowed_by_robots", lambda url: False)
    monkeypatch.setattr(image_scraper.time, "sleep", lambda sec: None)

    with pytest.raises(DisallowedByRobotsError):
        image_scraper.img_webS_srcList(urls)


def test_img_webs_srclist_keeps_other_results_when_some_urls_are_disallowed(monkeypatch: pytest.MonkeyPatch) -> None:
    urls = _two_pages(monkeypatch)
    monkeypatch.setattr(image_scraper, "is_allowed_by_robots", lambda url: "a.example.com" in url)
    monkeypatch.setattr(image_scraper.time, "sleep", lambda sec: None)

    assert image_scraper.img_webS_srcList(urls) == ["https://a.example.com/1.jpg"]


@pytest.mark.parametrize(
    ("configured", "crawl_delay", "expected"),
    [
        (1.0, None, 1.0),  # Crawl-delay の指定なし: 設定の間隔
        (1.0, 5.0, 5.0),  # Crawl-delay が大きい: そちらを使う
        (3.0, 2.0, 3.0),  # 設定の間隔が大きい: そちらを使う
        (0.0, None, 0.0),  # 間隔 0 の設定を許す
    ],
)
def test_wait_uses_larger_of_configured_interval_and_crawl_delay(
    monkeypatch: pytest.MonkeyPatch, configured: float, crawl_delay: float | None, expected: float
) -> None:
    http_client.configure(http_client.HttpConfig(page_interval_sec=configured))
    urls = _two_pages(monkeypatch)
    monkeypatch.setattr(image_scraper, "crawl_delay_for", lambda url: crawl_delay)
    sleeps: list[float] = []
    monkeypatch.setattr(image_scraper.time, "sleep", sleeps.append)

    image_scraper.img_webS_srcList(urls)
    assert sleeps == [expected]


def test_img_webs_srclist_does_not_fetch_robots_for_single_page_search(monkeypatch: pytest.MonkeyPatch) -> None:
    """利用者が指定した1ページの検索(SurDeep_imgthread)では、robots.txt を確認しない。"""
    monkeypatch.setattr(image_scraper, "is_allowed_by_robots", lambda url: pytest.fail("robots を確認してはいけない"))
    monkeypatch.setattr(image_scraper, "fetch_tree", lambda url: html.fromstring(PAGE_HTML))
    assert image_scraper.SurDeep_imgthread(PAGE_URL)


# --- ログ(#10) ---


def test_sur_deep_imgthread_logs_counts_per_extractor_for_coverage_checks(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(image_scraper, "fetch_tree", lambda url: html.fromstring(PAGE_HTML))
    with caplog.at_level(logging.INFO, logger="scraper.image_scraper"):
        image_scraper.SurDeep_imgthread(PAGE_URL)

    message = next(r.getMessage() for r in caplog.records if r.getMessage().startswith("SurDeep_imgthread"))
    assert "image URLs (img=4 a_href=2 a_img=1 p_img=1 data_src=1 srcset=0)" in message


def test_sur_deep_imgthread_logs_img_element_count_when_nothing_found(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    # data: だけの画像は、取得できないため収集されない(0件になる)
    page = '<html><body><img src="data:image/gif;base64,AAAA"></body></html>'
    monkeypatch.setattr(image_scraper, "fetch_tree", lambda url: html.fromstring(page))
    with caplog.at_level(logging.INFO, logger="scraper.image_scraper"):
        assert image_scraper.SurDeep_imgthread(PAGE_URL) == []
    assert any("no images found" in r.getMessage() and "1 <img>" in r.getMessage() for r in caplog.records)


# --- srcset(#37) ---

SRCSET_HTML = """
<html><body>
  <img src="small.jpg" srcset="small.jpg 400w, large.jpg 1600w, medium.jpg 800w">
  <img src="dpr.jpg" srcset="dpr.jpg 1x, dpr-2x.jpg 2x">
  <img src="same.jpg" srcset="same.jpg 400w, same-big.jpg 1200w">
  <img src="placeholder.gif" data-srcset="real-300.jpg 300w, real-900.jpg 900w">
  <picture>
    <source srcset="pic.webp 1x, pic-2x.webp 2x" type="image/webp">
    <img src="pic.jpg">
  </picture>
  <img src="nosrcset.jpg">
</body></html>
"""


def test_img_srcset_picks_the_largest_candidate_per_element(monkeypatch: pytest.MonkeyPatch) -> None:
    result = image_scraper.img_srcset(PAGE_URL, html.fromstring(SRCSET_HTML))
    assert result == [
        "https://example.com/dir/large.jpg",
        "https://example.com/dir/dpr-2x.jpg",
        "https://example.com/dir/same-big.jpg",
        "https://example.com/dir/real-900.jpg",
        "https://example.com/dir/pic-2x.webp",
    ]


def test_img_srcset_returns_nothing_for_a_page_without_srcset() -> None:
    assert image_scraper.img_srcset(PAGE_URL, html.fromstring("<html><body><img src='a.jpg'></body></html>")) == []


def test_img_srcset_resolves_urls_against_the_base() -> None:
    page = '<html><head><base href="https://cdn.example.net/x/"></head><body><img srcset="a.jpg 1x, b.jpg 2x"></body></html>'
    assert image_scraper.img_srcset(PAGE_URL, html.fromstring(page)) == ["https://cdn.example.net/x/b.jpg"]


def test_img_srcset_skips_unusable_candidates() -> None:
    page = '<html><body><img srcset="data:image/gif;base64,AAAA 1x"><img srcset="  "><img srcset="ok.jpg 1x"></body></html>'
    assert image_scraper.img_srcset(PAGE_URL, html.fromstring(page)) == ["https://example.com/dir/ok.jpg"]


def test_sur_deep_imgthread_collects_srcset_and_drops_the_smaller_src_variants(monkeypatch: pytest.MonkeyPatch) -> None:
    """同じ写真の小さい版(src)と最大版(srcset)が、重複して並ばない。"""
    monkeypatch.setattr(image_scraper, "fetch_tree", lambda url: html.fromstring(SRCSET_HTML))
    result = image_scraper.SurDeep_imgthread(PAGE_URL)

    base = "https://example.com/dir/"
    assert f"{base}large.jpg" in result
    assert f"{base}small.jpg" not in result  # src の小さい版は、最大版に置き換わる
    assert f"{base}dpr.jpg" not in result
    assert f"{base}placeholder.gif" not in result  # data-srcset の本物がある場合、プレースホルダーの src は除く
    assert f"{base}real-900.jpg" in result
    assert f"{base}pic-2x.webp" in result
    assert f"{base}nosrcset.jpg" in result  # srcset のない画像の src は、そのまま残る


def test_src_is_kept_when_it_is_the_largest_candidate(monkeypatch: pytest.MonkeyPatch) -> None:
    page = '<html><body><img src="big.jpg" srcset="small.jpg 400w, big.jpg 1600w"></body></html>'
    monkeypatch.setattr(image_scraper, "fetch_tree", lambda url: html.fromstring(page))
    assert image_scraper.SurDeep_imgthread(PAGE_URL) == ["https://example.com/dir/big.jpg"]


def test_same_src_used_by_an_image_without_srcset_is_still_dropped_documented_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """既知の制限: 同じ URL を、srcset のない別の <img> も使っている場合も、その URL は除かれる(まれなため許容)。"""
    page = '<html><body><img src="a.jpg" srcset="a.jpg 1x, a-big.jpg 2x"><img src="a.jpg"></body></html>'
    monkeypatch.setattr(image_scraper, "fetch_tree", lambda url: html.fromstring(page))
    assert image_scraper.SurDeep_imgthread(PAGE_URL) == ["https://example.com/dir/a-big.jpg"]


def test_srcset_count_is_in_the_log(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    monkeypatch.setattr(image_scraper, "fetch_tree", lambda url: html.fromstring(SRCSET_HTML))
    with caplog.at_level(logging.INFO, logger="scraper.image_scraper"):
        image_scraper.SurDeep_imgthread(PAGE_URL)
    messages = [r.getMessage() for r in caplog.records]
    assert any("srcset=5" in message for message in messages)
    assert any("dropped" in message and "smaller" in message for message in messages)


def test_srcset_svg_is_excluded_like_other_images(monkeypatch: pytest.MonkeyPatch) -> None:
    page = '<html><body><img srcset="logo.svg 1x, logo-2x.svg 2x"><img srcset="p.jpg 1x"></body></html>'
    monkeypatch.setattr(image_scraper, "fetch_tree", lambda url: html.fromstring(page))
    assert image_scraper.SurDeep_imgthread(PAGE_URL) == ["https://example.com/dir/p.jpg"]
    assert "https://example.com/dir/logo-2x.svg" in image_scraper.SurDeep_imgthread(PAGE_URL, include_svg=True)


def test_logs_do_not_contain_url_query_strings(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    monkeypatch.setattr(image_scraper, "fetch_tree", lambda url: html.fromstring(PAGE_HTML))
    with caplog.at_level(logging.DEBUG, logger="scraper"):
        image_scraper.SurDeep_imgthread(PAGE_URL + "?token=SECRET")
        monkeypatch.setattr(image_scraper.time, "sleep", lambda sec: None)
        image_scraper.img_webS_srcList([PAGE_URL + "?token=SECRET", "https://b.example.com/?sig=SECRET"])
    assert caplog.records
    assert all("SECRET" not in record.getMessage() for record in caplog.records)


# --- 基準URL: リダイレクト後のURLと <base href>(#16) ---

REQUESTED_URL = "http://example.com/gallery"
FINAL_URL = "https://example.com/gallery/"  # http->https と末尾 / の付与を伴うリダイレクト後

RELATIVE_HTML = """
<html><body>
  <img src="./a.jpg">
  <p><img src="../p.png"></p>
  <a href="./big.jpg"><img src="thumb.gif"></a>
</body></html>
"""


def _tree(text: str, base_url: str | None = None) -> html.HtmlElement:
    return html.fromstring(text.encode(), base_url=base_url)


@pytest.mark.parametrize(
    ("func", "expected"),
    [
        (image_scraper.img_web_surfaceList, ["a.jpg", "p.png", "thumb.gif"]),
        (image_scraper.img_web_AHREFsrc, ["big.jpg"]),
        (image_scraper.img_web_Aimgsrc, ["thumb.gif"]),
        (image_scraper.web_P_imgsrc, ["p.png"]),
    ],
)
def test_extractors_resolve_against_tree_base_url_not_requested_url(
    func: Callable[[str, html.HtmlElement | None], list[str]], expected: list[str]
) -> None:
    result = func(REQUESTED_URL, _tree(RELATIVE_HTML, base_url=FINAL_URL))
    # "../p.png" はリダイレクト後の /gallery/ から1つ上(ルート)で解決される
    resolved = {
        "a.jpg": "https://example.com/gallery/a.jpg",
        "p.png": "https://example.com/p.png",
        "thumb.gif": "https://example.com/gallery/thumb.gif",
        "big.jpg": "https://example.com/gallery/big.jpg",
    }
    assert result == [resolved[name] for name in expected]


def test_extractor_falls_back_to_given_url_when_tree_has_no_base_url() -> None:
    result = image_scraper.img_web_surfaceList("https://example.com/dir/page.html", _tree(RELATIVE_HTML))
    assert result[0] == "https://example.com/dir/a.jpg"


def test_sur_deep_imgthread_uses_redirected_url_from_fetch_tree(monkeypatch: pytest.MonkeyPatch) -> None:
    """fetch_tree から SurDeep_imgthread まで通しで、リダイレクト後の URL が基準になる。"""
    response = FakeResponse(content=RELATIVE_HTML, url=FINAL_URL)
    monkeypatch.setattr(http_client, "_get", lambda url, headers=None: response)

    assert image_scraper.SurDeep_imgthread(REQUESTED_URL) == [
        "https://example.com/gallery/a.jpg",
        "https://example.com/p.png",
        "https://example.com/gallery/thumb.gif",
        "https://example.com/gallery/big.jpg",
    ]


def test_img_webs_srclist_uses_redirected_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(image_scraper, "fetch_tree", lambda url: _tree(RELATIVE_HTML, base_url=FINAL_URL))
    monkeypatch.setattr(image_scraper.time, "sleep", lambda sec: None)

    assert image_scraper.img_webS_srcList([REQUESTED_URL]) == [
        "https://example.com/gallery/a.jpg",
        "https://example.com/p.png",
        "https://example.com/gallery/thumb.gif",
    ]


@pytest.mark.parametrize(
    ("base_href", "expected"),
    [
        ("/assets/", "https://example.com/assets/x.jpg"),  # ルート相対
        ("img/", "https://example.com/gallery/img/x.jpg"),  # 相対は基準 URL を基準にする
        ("https://cdn.example.net/pics/", "https://cdn.example.net/pics/x.jpg"),  # 絶対
        ("//cdn.example.net/pics/", "https://cdn.example.net/pics/x.jpg"),  # プロトコル相対
    ],
)
def test_base_href_is_applied(base_href: str, expected: str) -> None:
    page = f'<html><head><base href="{base_href}"></head><body><img src="x.jpg"></body></html>'
    assert image_scraper.img_web_surfaceList(REQUESTED_URL, _tree(page, base_url=FINAL_URL)) == [expected]


def test_base_href_applies_when_tree_has_no_base_url() -> None:
    page = '<html><head><base href="/assets/"></head><body><img src="x.jpg"></body></html>'
    assert image_scraper.img_web_surfaceList("https://example.com/dir/page.html", _tree(page)) == [
        "https://example.com/assets/x.jpg"
    ]


def test_blank_base_href_is_ignored_and_first_non_blank_wins() -> None:
    page = (
        '<html><head><base href="  "><base href="/first/"><base href="/second/"></head>'
        '<body><img src="x.jpg"></body></html>'
    )
    assert image_scraper.img_web_surfaceList(REQUESTED_URL, _tree(page, base_url=FINAL_URL)) == [
        "https://example.com/first/x.jpg"
    ]


def test_absolute_src_is_not_affected_by_base_href() -> None:
    page = '<html><head><base href="/assets/"></head><body><img src="https://other.example.org/y.jpg"></body></html>'
    assert image_scraper.img_web_surfaceList(REQUESTED_URL, _tree(page, base_url=FINAL_URL)) == [
        "https://other.example.org/y.jpg"
    ]


# --- 遅延読み込み(data-src)の絶対化 ---

LAZY_HTML = """
<html><body>
  <img src="/lazy/a.jpg" data-src="/lazy/a.jpg">
  <img src="placeholder.gif" data-src="b.jpg">
  <img data-src="https://cdn.example.net/c.jpg">
</body></html>
"""


def test_data_src_is_deduplicated_with_src_of_the_same_image() -> None:
    """src(絶対)と data-src(相対)が同じ画像を指す場合に、1件にまとまる。"""
    tree = _tree(LAZY_HTML)
    merged = image_scraper._dedupe(
        image_scraper.img_web_surfaceList(PAGE_URL, tree) + image_scraper.detaSlider(PAGE_URL, tree)
    )
    assert merged == [
        "https://example.com/lazy/a.jpg",  # src と data-src の重複は1件
        "https://example.com/dir/placeholder.gif",
        "https://example.com/dir/b.jpg",
        "https://cdn.example.net/c.jpg",
    ]


def test_data_src_uses_redirected_url_and_base_href() -> None:
    tree = _tree('<html><body><img data-src="x.jpg"></body></html>', base_url=FINAL_URL)
    assert image_scraper.detaSlider(REQUESTED_URL, tree) == ["https://example.com/gallery/x.jpg"]

    page = '<html><head><base href="/assets/"></head><body><img data-src="x.jpg"></body></html>'
    assert image_scraper.detaSlider(REQUESTED_URL, _tree(page, base_url=FINAL_URL)) == [
        "https://example.com/assets/x.jpg"
    ]


def test_sur_deep_imgthread_collects_lazy_images_as_absolute_urls(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(image_scraper, "fetch_tree", lambda url: html.fromstring(LAZY_HTML))
    result = image_scraper.SurDeep_imgthread(PAGE_URL)

    assert "https://example.com/lazy/a.jpg" in result
    assert result.count("https://example.com/lazy/a.jpg") == 1
    assert "https://example.com/dir/b.jpg" in result
    assert not [item for item in result if item.startswith("/") or not item.startswith("http")]  # 相対URLが残らない


# --- SVG と、取得できないスキーム(#38) ---

SVG_HTML = """
<html><body>
  <img src="/static/logo.svg">
  <img src="/static/icon.SVG?v=2">
  <img src="photo1.jpg">
  <img src="data:image/gif;base64,R0lGODlhAQABAAAAACw=" data-src="photo2.jpg">
  <a href="/files/diagram.svg"><img src="thumb.png"></a>
  <img src="data:image/svg+xml,%3Csvg%3E%3C/svg%3E">
</body></html>
"""

    # 並びは、抽出方法の順(img[src]、a/img、data-src)。data-src の photo2.jpg は最後になる
PHOTOS = ["https://example.com/dir/photo1.jpg", "https://example.com/dir/thumb.png", "https://example.com/dir/photo2.jpg"]


def _svg_page(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(image_scraper, "fetch_tree", lambda url: html.fromstring(SVG_HTML))
    monkeypatch.setattr(image_scraper.time, "sleep", lambda sec: None)


def test_svg_is_excluded_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    _svg_page(monkeypatch)
    assert image_scraper.SurDeep_imgthread(PAGE_URL) == PHOTOS


def test_svg_is_kept_when_requested(monkeypatch: pytest.MonkeyPatch) -> None:
    _svg_page(monkeypatch)
    result = image_scraper.SurDeep_imgthread(PAGE_URL, include_svg=True)
    assert "https://example.com/static/logo.svg" in result
    assert "https://example.com/static/icon.SVG?v=2" in result
    assert set(PHOTOS) <= set(result)


def test_data_and_other_unfetchable_urls_are_never_collected(monkeypatch: pytest.MonkeyPatch) -> None:
    """data: のプレースホルダーは、include_svg に関わらず結果に入らない(requests で取得できないため)。"""
    _svg_page(monkeypatch)
    for include_svg in (False, True):
        result = image_scraper.SurDeep_imgthread(PAGE_URL, include_svg=include_svg)
        assert not [item for item in result if not item.startswith(("http://", "https://"))]


def test_img_webs_srclist_excludes_svg_by_default_and_can_keep_it(monkeypatch: pytest.MonkeyPatch) -> None:
    _svg_page(monkeypatch)
    default = image_scraper.img_webS_srcList([PAGE_URL])
    assert not [item for item in default if item.lower().split("?")[0].endswith(".svg")]
    assert "https://example.com/dir/photo1.jpg" in default

    kept = image_scraper.img_webS_srcList([PAGE_URL], include_svg=True)
    assert "https://example.com/static/logo.svg" in kept


def test_excluded_svg_count_is_logged(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    _svg_page(monkeypatch)
    with caplog.at_level(logging.INFO, logger="scraper.image_scraper"):
        image_scraper.SurDeep_imgthread(PAGE_URL)
    messages = [r.getMessage() for r in caplog.records]
    assert any("excluded 2 SVG" in message for message in messages)  # logo.svg と icon.SVG(a href の diagram.svg は拡張子判定で別)


def test_no_svg_log_when_nothing_is_excluded(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    monkeypatch.setattr(image_scraper, "fetch_tree", lambda url: html.fromstring(PAGE_HTML))
    with caplog.at_level(logging.INFO, logger="scraper.image_scraper"):
        image_scraper.SurDeep_imgthread(PAGE_URL)
    assert not any("SVG" in r.getMessage() for r in caplog.records)


# --- style 属性の url(...) とフォールバック抽出 ---


STYLE_HTML = """
<html><body>
  <img src="icon.png">
  <div style="background-image: url('bg1.jpg')"></div>
  <div style='background: transparent url("/assets/bg2.webp") 0 0 no-repeat, url("bg1.jpg")'></div>
  <div style="background-image: url(data:image/gif;base64,AAAA)"></div>
</body></html>
"""


def test_img_style_url_extracts_and_resolves_css_urls() -> None:
    assert image_scraper.img_style_url(PAGE_URL, html.fromstring(STYLE_HTML)) == [
        "https://example.com/dir/bg1.jpg",
        "https://example.com/assets/bg2.webp",
    ]


def test_sur_deep_imgthread_includes_style_urls_after_standard_images(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(image_scraper, "fetch_tree", lambda url: html.fromstring(STYLE_HTML))
    assert image_scraper.SurDeep_imgthread(PAGE_URL) == [
        "https://example.com/dir/icon.png",
        "https://example.com/dir/bg1.jpg",
        "https://example.com/assets/bg2.webp",
    ]


def test_sur_deep_imgthread_extracts_style_only_page_without_checking_robots(monkeypatch: pytest.MonkeyPatch) -> None:
    page = '<html><body><div style="background: url(only.webp) no-repeat"></div></body></html>'
    monkeypatch.setattr(image_scraper, "is_allowed_by_robots", lambda url: pytest.fail("robots を確認してはいけない"))
    monkeypatch.setattr(image_scraper, "fetch_tree", lambda url: html.fromstring(page))
    assert image_scraper.SurDeep_imgthread(PAGE_URL) == ["https://example.com/dir/only.webp"]


def test_sur_deep_imgthread_linked_fallback_respects_robots_and_collects_allowed_pages(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gallery = """
    <html><body>
      <a href="/nav">Menu</a>
      <a href="/denied/1"><img src="data:image/gif;base64,AAAA"></a>
      <a href="/allowed/1"><img src=""></a>
      <a href="/allowed/2"><span style="background: none"></span></a>
    </body></html>
    """
    sub_pages = {
        "https://example.com/allowed/1": '<html><body><img src="/full/1.jpg"></body></html>',
        "https://example.com/allowed/2": '<html><body><img src="/full/2.webp"></body></html>',
    }
    fetched: list[str] = []

    def fake_fetch(url: str) -> html.HtmlElement:
        fetched.append(url)
        if url == PAGE_URL:
            return html.fromstring(gallery)
        return html.fromstring(sub_pages[url])

    sleeps: list[float] = []
    monkeypatch.setattr(image_scraper, "fetch_tree", fake_fetch)
    monkeypatch.setattr(image_scraper, "is_allowed_by_robots", lambda url: "/denied/" not in url)
    monkeypatch.setattr(image_scraper.time, "sleep", sleeps.append)

    assert image_scraper.SurDeep_imgthread(PAGE_URL) == [
        "https://example.com/full/1.jpg",
        "https://example.com/full/2.webp",
    ]
    assert fetched == [
        PAGE_URL,
        "https://example.com/allowed/1",
        "https://example.com/allowed/2",
    ]
    assert sleeps == [_interval()]


def test_sur_deep_imgthread_linked_fallback_limits_number_of_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    links = "".join(f'<a href="/p/{i}"><img src=""></a>' for i in range(10))
    gallery = f"<html><body>{links}</body></html>"
    fetched: list[str] = []

    def fake_fetch(url: str) -> html.HtmlElement:
        fetched.append(url)
        if url == PAGE_URL:
            return html.fromstring(gallery)
        return html.fromstring(f'<html><body><img src="{url}/img.jpg"></body></html>')

    monkeypatch.setattr(image_scraper, "fetch_tree", fake_fetch)
    monkeypatch.setattr(image_scraper.time, "sleep", lambda sec: None)

    result = image_scraper.SurDeep_imgthread(PAGE_URL)
    assert len(result) == image_scraper._MAX_FALLBACK_LINK_PAGES
    assert len(fetched) == 1 + image_scraper._MAX_FALLBACK_LINK_PAGES


def test_sur_deep_imgthread_does_not_follow_plain_text_links_when_no_images_found(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    page = '<html><body><a href="/other">plain text link</a></body></html>'
    monkeypatch.setattr(image_scraper, "is_allowed_by_robots", lambda url: pytest.fail("robots を確認してはいけない"))
    monkeypatch.setattr(image_scraper, "fetch_tree", lambda url: html.fromstring(page))
    assert image_scraper.SurDeep_imgthread(PAGE_URL) == []


# --- use_fallback=False と tree(inspect 用。#a) ---

GALLERY_WITHOUT_IMAGES = """
<html><body>
  <a href="/allowed/1"><img src=""></a>
  <a href="/allowed/2"><img src=""></a>
</body></html>
"""


def test_use_fallback_false_does_not_follow_links_even_when_the_page_has_no_images(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ページ内に画像が0件でも、リンク先を取得しない(別ページの取得が発生しない)。"""
    fetched: list[str] = []

    def fake_fetch(url: str) -> html.HtmlElement:
        fetched.append(url)
        return html.fromstring(GALLERY_WITHOUT_IMAGES)

    monkeypatch.setattr(image_scraper, "fetch_tree", fake_fetch)
    monkeypatch.setattr(image_scraper.time, "sleep", lambda sec: None)

    assert image_scraper.SurDeep_imgthread(PAGE_URL, use_fallback=False) == []
    assert fetched == [PAGE_URL]  # 元のページだけ。リンク先は取得しない


def test_use_fallback_default_still_follows_links(monkeypatch: pytest.MonkeyPatch) -> None:
    """既定の挙動は変わらない(use_fallback=True)。"""
    fetched: list[str] = []

    def fake_fetch(url: str) -> html.HtmlElement:
        fetched.append(url)
        if url == PAGE_URL:
            return html.fromstring(GALLERY_WITHOUT_IMAGES)
        return html.fromstring(f'<html><body><img src="{url}/x.jpg"></body></html>')

    monkeypatch.setattr(image_scraper, "fetch_tree", fake_fetch)
    monkeypatch.setattr(image_scraper.time, "sleep", lambda sec: None)

    assert len(image_scraper.SurDeep_imgthread(PAGE_URL)) == 2
    assert len(fetched) == 3  # 元のページ + リンク先 2 ページ


def test_use_fallback_false_does_not_run_plugins(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(image_scraper, "fetch_tree", lambda url: html.fromstring(PAGE_HTML))
    calls: list[str] = []

    def plugin(url: str, tree: html.HtmlElement, *, include_svg: bool = False) -> list[str]:
        calls.append(url)
        return ["from-plugin.jpg"]

    plugins.register_fallback_collector(plugin)
    result = image_scraper.SurDeep_imgthread(PAGE_URL, use_fallback=False)
    assert calls == []  # プラグインは実行されない
    assert "https://example.com/dir/from-plugin.jpg" not in result
    assert result  # ページ単体の抽出結果は得られる


def test_use_fallback_true_runs_plugins_and_replaces_the_result(monkeypatch: pytest.MonkeyPatch) -> None:
    """use_fallback=False との対比: 既定ではプラグインが実行され、通常の結果を置き換える。"""
    monkeypatch.setattr(image_scraper, "fetch_tree", lambda url: html.fromstring(PAGE_HTML))
    plugins.register_fallback_collector(lambda url, tree, *, include_svg=False: ["only.jpg"])
    assert image_scraper.SurDeep_imgthread(PAGE_URL) == ["https://example.com/dir/only.jpg"]


def test_a_given_tree_is_used_without_fetching_the_page(monkeypatch: pytest.MonkeyPatch) -> None:
    """取得済みのツリーを渡すと、ページを取得しない(inspect が同じページを2回取得しないため)。"""
    monkeypatch.setattr(image_scraper, "fetch_tree", lambda url: pytest.fail("ページを取得してはいけない"))
    tree = html.fromstring(PAGE_HTML)
    result = image_scraper.SurDeep_imgthread(PAGE_URL, tree=tree)
    assert "https://example.com/dir/top.jpg" in result


def test_a_given_tree_gives_the_same_result_as_fetching(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(image_scraper, "fetch_tree", lambda url: html.fromstring(PAGE_HTML))
    fetched = image_scraper.SurDeep_imgthread(PAGE_URL)
    given = image_scraper.SurDeep_imgthread(PAGE_URL, tree=html.fromstring(PAGE_HTML))
    assert given == fetched


def test_sur_deep_imgthread_uses_fallback_plugin_when_it_returns_urls(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(image_scraper, "fetch_tree", lambda url: html.fromstring(PAGE_HTML))
    plugins.register_fallback_collector(
        lambda url, tree, *, include_svg=False: ["custom/1.jpg", "custom/icon.svg", "custom/1.jpg"]
    )
    assert image_scraper.SurDeep_imgthread(PAGE_URL) == ["https://example.com/dir/custom/1.jpg"]
    assert image_scraper.SurDeep_imgthread(PAGE_URL, include_svg=True) == [
        "https://example.com/dir/custom/1.jpg",
        "https://example.com/dir/custom/icon.svg",
    ]
