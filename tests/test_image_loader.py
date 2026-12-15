import io

from PIL import Image, UnidentifiedImageError
import pytest

from app.services import image_loader
from app.services.image_loader import fit_size, load_image
from scraper.http_client import NotAnImageError


@pytest.mark.parametrize(
    ("src", "box", "expected"),
    [
        ((400, 200), (200, 200), (200, 100)),  # 幅に合わせて縮小
        ((200, 400), (200, 200), (100, 200)),  # 高さに合わせて縮小
        ((100, 50), (800, 600), (100, 50)),  # 拡大しない
        ((400, 200), (400, 200), (400, 200)),  # ちょうど収まる
        ((1000, 1), (10, 10), (10, 1)),  # 極端な縦横比でも 0 にならない
        ((1, 1000), (10, 10), (1, 10)),
    ],
)
def test_fit_size(src: tuple[int, int], box: tuple[int, int], expected: tuple[int, int]) -> None:
    assert fit_size(*src, *box) == expected


def test_fit_size_keeps_minimum_one_pixel() -> None:
    assert fit_size(10000, 10, 5, 5) == (5, 1)


@pytest.mark.parametrize("args", [(0, 10, 10, 10), (10, 0, 10, 10), (10, 10, 0, 10), (10, 10, 10, 0), (-1, 10, 10, 10)])
def test_fit_size_invalid_input_returns_one_pixel(args: tuple[int, int, int, int]) -> None:
    assert fit_size(*args) == (1, 1)


def _png_bytes(size: tuple[int, int]) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, "red").save(buffer, format="PNG")
    return buffer.getvalue()


def test_load_image_decodes_fetched_bytes(monkeypatch: pytest.MonkeyPatch) -> None:
    requested: list[tuple[str, str | None]] = []

    def fake_fetch(url: str, referer: str | None = None) -> bytes:
        requested.append((url, referer))
        return _png_bytes((30, 20))

    monkeypatch.setattr(image_loader, "fetch_bytes", fake_fetch)
    image = load_image("https://example.com/a.png")
    assert image.size == (30, 20)
    assert requested == [("https://example.com/a.png", None)]


def test_load_image_passes_referer_to_fetch(monkeypatch: pytest.MonkeyPatch) -> None:
    requested: list[tuple[str, str | None]] = []

    def fake_fetch(url: str, referer: str | None = None) -> bytes:
        requested.append((url, referer))
        return _png_bytes((10, 10))

    monkeypatch.setattr(image_loader, "fetch_bytes", fake_fetch)
    load_image("https://cdn.example.net/a.png", "https://example.com/gallery/")
    assert requested == [("https://cdn.example.net/a.png", "https://example.com/gallery/")]


def test_load_image_raises_on_undecodable_data(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(image_loader, "fetch_bytes", lambda url, referer=None: b"<html>not an image</html>")
    with pytest.raises(UnidentifiedImageError):
        load_image("https://example.com/a.png")


def test_load_image_reports_an_html_page_as_not_an_image_not_as_a_decode_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """URL が .jpg で終わる HTML のページ(Wikimedia の画像の詳細ページなど)は、「画像ではない応答」として報告される。

    Pillow の UnidentifiedImageError(原因が分かりにくい)ではなく、通信層の NotAnImageError になる。通信層を通して確認する。
    """
    from conftest import FakeResponse
    from scraper import http_client

    page = FakeResponse(content=b"<html>File page</html>", headers={"Content-Type": "text/html; charset=UTF-8"})
    monkeypatch.setattr(http_client, "_get", lambda url, headers=None: page)
    with pytest.raises(NotAnImageError):
        load_image("https://commons.example.org/wiki/File:Example.jpg", "https://commons.example.org/wiki/Category:X")
    assert page.closed
