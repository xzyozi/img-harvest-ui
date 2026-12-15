from lxml import html

from scraper.diagnostics import SourceReport, inspect_tree

PAGE = "https://example.com/dir/page.html"

RICH_HTML = """
<html><head>
  <meta property="og:image" content="/og/cover.jpg">
  <base href="https://example.com/assets/">
</head><body>
  <img src="a.jpg" data-src="b.jpg" data-original="c.jpg" data-lazy-src="d.jpg">
  <img srcset="e-1x.jpg 1x, e-2x.jpg 2x" data-srcset="f-400.jpg 400w,f-800.jpg 800w">
  <picture><source srcset="g.webp 1x, g-2x.webp 2x" type="image/webp"><img src="g.jpg"></picture>
  <a href="big.JPG?w=800">img</a>
  <a href="/gallery/123">page</a>
  <a href="mailto:x@example.com">mail</a>
  <a href="javascript:void(0)">js</a>
  <a href="#top">top</a>
  <div style="background-image: url('bg1.jpg'); color: red"></div>
  <div style='background:url("bg2.png") no-repeat, url(bg3.gif)'></div>
</body></html>
"""


def _by_name(html_text: str = RICH_HTML, base_url: str | None = None) -> dict[str, list[str]]:
    tree = html.fromstring(html_text.encode(), base_url=base_url)
    return {report.name: report.urls for report in inspect_tree(PAGE, tree)}


def test_each_way_of_writing_an_image_is_detected_and_resolved() -> None:
    found = _by_name()
    base = "https://example.com/assets/"  # <base href> が基準になる
    assert found["img[src]"] == [f"{base}a.jpg", f"{base}g.jpg"]
    assert found["img[data-src]"] == [f"{base}b.jpg"]
    assert found["img[data-original]"] == [f"{base}c.jpg"]
    assert found["img[data-lazy-src]"] == [f"{base}d.jpg"]
    # srcset は、収集と同じく、要素ごとに最大の候補を1つ数える。srcset と data-srcset が両方ある要素は、候補を合わせて最大を選ぶ
    assert found["img[srcset/data-srcset] の最大"] == [f"{base}f-800.jpg"]
    assert found["source[srcset] の最大"] == [f"{base}g-2x.webp"]
    assert found["a[href] 画像の拡張子"] == [f"{base}big.JPG?w=800"]
    assert found["style の background-image"] == [f"{base}bg1.jpg", f"{base}bg2.png", f"{base}bg3.gif"]
    assert found["meta og:image"] == ["https://example.com/og/cover.jpg"]


def test_links_without_image_extension_exclude_mail_script_and_fragment_links() -> None:
    found = _by_name()
    assert found["a[href] 拡張子なし(画像かは取得するまで不明)"] == ["https://example.com/gallery/123"]


def test_page_without_images_reports_empty_lists_for_every_source() -> None:
    found = _by_name("<html><body><p>no images</p></body></html>")
    assert found
    assert all(urls == [] for urls in found.values())


def test_urls_are_deduplicated_in_order() -> None:
    found = _by_name('<html><body><img src="a.jpg"><img src="b.jpg"><img src="a.jpg"></body></html>')
    assert found["img[src]"] == ["https://example.com/dir/a.jpg", "https://example.com/dir/b.jpg"]


def test_redirected_base_url_is_used() -> None:
    found = _by_name('<html><body><img src="./a.jpg"></body></html>', base_url="https://example.com/final/")
    assert found["img[src]"] == ["https://example.com/final/a.jpg"]


def test_srcset_ignores_blank_entries() -> None:
    found = _by_name('<html><body><img srcset=" , a.jpg 1x, ,b.jpg 2x,"></body></html>')
    assert found["img[srcset/data-srcset] の最大"] == ["https://example.com/dir/b.jpg"]  # 最大の1つ


def test_srcset_reports_one_best_candidate_per_element() -> None:
    page = '<html><body><img srcset="a-1x.jpg 1x, a-2x.jpg 2x"><img srcset="b-400.jpg 400w, b-800.jpg 800w"></body></html>'
    found = _by_name(page)
    assert found["img[srcset/data-srcset] の最大"] == ["https://example.com/dir/a-2x.jpg", "https://example.com/dir/b-800.jpg"]


def test_data_srcset_alone_is_reported() -> None:
    found = _by_name('<html><body><img src="p.gif" data-srcset="r-300.jpg 300w, r-900.jpg 900w"></body></html>')
    assert found["img[srcset/data-srcset] の最大"] == ["https://example.com/dir/r-900.jpg"]


def test_srcset_with_commas_in_urls_is_parsed_per_spec() -> None:
    page = '<html><body><img srcset="https://c.example/w_100,h_100/x.jpg 100w, https://c.example/w_900,h_900/x.jpg 900w"></body></html>'
    assert _by_name(page)["img[srcset/data-srcset] の最大"] == ["https://c.example/w_900,h_900/x.jpg"]


def test_missed_returns_urls_not_in_the_collected_result() -> None:
    report = SourceReport("x", ["https://e.com/1.jpg", "https://e.com/2.jpg", "https://e.com/3.jpg"])
    assert report.missed({"https://e.com/2.jpg"}) == ["https://e.com/1.jpg", "https://e.com/3.jpg"]
    assert report.missed(set(report.urls)) == []
    assert report.missed(set()) == report.urls
