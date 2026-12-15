from collections.abc import Callable

from lxml import html
import pytest

from scraper import image_scraper

PAGE_URL = "https://example.com/dir/page.html"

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


def test_deta_slider_returns_data_src_as_is(tree: html.HtmlElement) -> None:
    # 既知の制限: data-src は絶対化されない
    assert image_scraper.detaSlider(PAGE_URL, tree) == ["/lazy/slide1.webp"]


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
        "/lazy/slide1.webp",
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
    assert sleeps == [image_scraper.PAGE_INTERVAL_SEC] * 2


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
        (image_scraper.detaSlider, ["/lazy/ok.webp"]),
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
        "/lazy/ok.webp",
    ]


def test_img_webs_srclist_skips_blank_src(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(image_scraper, "fetch_tree", lambda url: html.fromstring(BLANK_SRC_HTML))
    monkeypatch.setattr(image_scraper.time, "sleep", lambda sec: None)

    result = image_scraper.img_webS_srcList([PAGE_URL])
    assert not PAGE_URLS & set(result)
    assert result == ["https://example.com/dir/ok.jpg", "https://example.com/dir/in_p.png"]
