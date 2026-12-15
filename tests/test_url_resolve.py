import pytest

from scraper.url_resolve import IMG_STYLE, is_image_url, is_svg_url, resolve_img_url

BASE = "https://example.com/dir/page.html"


@pytest.mark.parametrize(
    ("src", "expected"),
    [
        ("https://cdn.example.net/a.jpg", "https://cdn.example.net/a.jpg"),  # 絶対URL
        ("//cdn.example.net/a.jpg", "https://cdn.example.net/a.jpg"),  # プロトコル相対
        ("/img/a.jpg", "https://example.com/img/a.jpg"),  # ルート相対
        ("a.jpg", "https://example.com/dir/a.jpg"),  # 相対
        ("./a.jpg", "https://example.com/dir/a.jpg"),
        ("../a.jpg", "https://example.com/a.jpg"),
        ("a.jpg?w=800", "https://example.com/dir/a.jpg?w=800"),  # クエリ付き
        ("  /img/a.jpg  ", "https://example.com/img/a.jpg"),  # 前後の空白
    ],
)
def test_resolve_img_url(src: str, expected: str) -> None:
    assert resolve_img_url(BASE, src) == expected


@pytest.mark.parametrize("src", ["", "   ", "\n\t", "#", "#top", "  #frag  "])
def test_resolve_img_url_returns_none_for_empty_or_fragment_only(src: str) -> None:
    # urljoin は空文字・# だけの src に対して base_url(ページ自身)を返してしまう
    assert resolve_img_url(BASE, src) is None


@pytest.mark.parametrize(
    "src",
    [
        "data:image/gif;base64,R0lGODlhAQABAAAAACw=",  # 遅延読み込みのプレースホルダー
        "data:image/svg+xml,%3Csvg%3E%3C/svg%3E",
        "javascript:void(0)",
        "blob:https://example.com/1234",
        "mailto:a@example.com",
        "tel:+81000000000",
        "ftp://example.com/a.jpg",
        "file:///C:/a.jpg",
        "about:blank",
        "  DATA:image/png;base64,AAAA  ",  # 大文字・前後の空白
    ],
)
def test_resolve_img_url_returns_none_for_schemes_that_cannot_be_fetched(src: str) -> None:
    assert resolve_img_url(BASE, src) is None


@pytest.mark.parametrize("src", ["https://example.com/a.jpg", "http://example.com/a.jpg", "//cdn.example.net/a.jpg", "a.jpg"])
def test_resolve_img_url_keeps_http_and_https(src: str) -> None:
    resolved = resolve_img_url(BASE, src)
    assert resolved is not None
    assert resolved.startswith(("http://", "https://"))


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/logo.svg",
        "https://example.com/LOGO.SVG",
        "https://example.com/logo.svg?v=3",
        "https://example.com/logo.svg#icon",
        "https://example.com/logo.svgz",
        "https://example.com/a/b.c/logo.svg",
    ],
)
def test_is_svg_url_detects_svg_by_path_extension(url: str) -> None:
    assert is_svg_url(url)


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/photo.jpg",
        "https://example.com/svg",  # 拡張子ではない
        "https://example.com/svg/photo.png",  # ディレクトリ名
        "https://example.com/photo.png?format=svg",  # クエリ側にだけある
        "https://example.com/photo.svg.png",
        "",
    ],
)
def test_is_svg_url_ignores_non_svg(url: str) -> None:
    assert not is_svg_url(url)


@pytest.mark.parametrize("ext", IMG_STYLE)
def test_is_image_url_known_extensions(ext: str) -> None:
    assert is_image_url(f"https://example.com/a.{ext}")


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/a.JPG",  # 大文字
        "https://example.com/a.jpg?w=800",  # クエリ付き
        "https://example.com/a.png#frag",  # フラグメント付き
    ],
)
def test_is_image_url_ignores_case_query_fragment(url: str) -> None:
    assert is_image_url(url)


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/page.html",
        "https://example.com/jpg",  # 拡張子ではない
        "https://example.com/a.jpg/index.html",
        "https://example.com/?file=a.jpg",  # クエリ側にだけ拡張子がある
        "",
    ],
)
def test_is_image_url_rejects_non_images(url: str) -> None:
    assert not is_image_url(url)
