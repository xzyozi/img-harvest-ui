import pytest

from scraper.url_resolve import IMG_STYLE, is_image_url, resolve_img_url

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
