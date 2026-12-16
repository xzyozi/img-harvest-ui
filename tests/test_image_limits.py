"""小さい画像と極端な縦横比の除外(旧版 SC_Viewer v13 の仕様)と、その設定。"""

import io
from pathlib import Path

from PIL import Image
import pytest

from app.services import image_loader
from app.services.image_loader import ImageExcludedError, ImageLimits, load_image
from app.services.search import describe_error
from app.storage.settings import Settings, load_settings

LIMITS = ImageLimits()  # 既定値は旧版と同じ


def test_defaults_match_the_legacy_viewer() -> None:
    assert (LIMITS.small_width, LIMITS.aspect_low, LIMITS.aspect_high) == (150, 0.277, 3.62)


@pytest.mark.parametrize(
    ("width", "height"),
    [
        (800, 600),  # 通常
        (151, 151),  # 幅の境界の1つ上
        (1000, 278),  # 高さ/幅 = 0.278。横長の境界の1つ上
        (1000, 3619),  # 高さ/幅 = 3.619。縦長の境界の1つ下
        (200, 200),
    ],
)
def test_normal_images_pass(width: int, height: int) -> None:
    LIMITS.check(width, height)


@pytest.mark.parametrize(
    ("width", "height", "word"),
    [
        (150, 150, "小さい"),  # 幅 150 以下は除外(境界を含む)
        (100, 100, "小さい"),
        (1, 1, "小さい"),
        (1000, 277, "横長"),  # 高さ/幅 = 0.277 以下は除外(境界を含む)
        (1000, 100, "横長"),
        (1000, 3620, "縦長"),  # 高さ/幅 = 3.62 以上は除外(境界を含む)
        (200, 2000, "縦長"),
    ],
)
def test_excluded_images_raise_with_a_reason(width: int, height: int, word: str) -> None:
    with pytest.raises(ImageExcludedError, match=word):
        LIMITS.check(width, height)


def test_width_check_comes_before_aspect_check() -> None:
    with pytest.raises(ImageExcludedError, match="小さい"):
        LIMITS.check(100, 1000)  # 縦長でもあるが、小さい画像として報告する


def test_zero_small_width_disables_the_width_check() -> None:
    ImageLimits(small_width=0).check(1, 1)


@pytest.mark.parametrize(("width", "height"), [(0, 10), (10, 0), (-1, 10)])
def test_invalid_size_is_excluded(width: int, height: int) -> None:
    with pytest.raises(ImageExcludedError):
        LIMITS.check(width, height)


def test_custom_limits_are_used() -> None:
    limits = ImageLimits(small_width=500, aspect_low=0.5, aspect_high=2.0)
    with pytest.raises(ImageExcludedError):
        limits.check(500, 500)
    with pytest.raises(ImageExcludedError):
        limits.check(1000, 400)
    with pytest.raises(ImageExcludedError):
        limits.check(1000, 2000)
    limits.check(1000, 1000)


# --- load_image への組み込み ---


def _png(size: tuple[int, int]) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, "red").save(buffer, format="PNG")
    return buffer.getvalue()


def _serve(monkeypatch: pytest.MonkeyPatch, data: bytes) -> None:
    monkeypatch.setattr(image_loader, "fetch_bytes", lambda url, referer=None: data)


def test_load_image_without_limits_keeps_small_images(monkeypatch: pytest.MonkeyPatch) -> None:
    _serve(monkeypatch, _png((50, 50)))
    assert load_image("https://example.com/a.png").size == (50, 50)  # 診断用(--verify など)は除外しない


def test_load_image_with_limits_excludes_small_images(monkeypatch: pytest.MonkeyPatch) -> None:
    _serve(monkeypatch, _png((50, 50)))
    with pytest.raises(ImageExcludedError):
        load_image("https://example.com/a.png", None, LIMITS)


def test_load_image_with_limits_returns_normal_images(monkeypatch: pytest.MonkeyPatch) -> None:
    _serve(monkeypatch, _png((400, 300)))
    assert load_image("https://example.com/a.png", None, LIMITS).size == (400, 300)


def test_exclusion_is_decided_before_decoding(monkeypatch: pytest.MonkeyPatch) -> None:
    _serve(monkeypatch, _png((50, 50)))
    decoded: list[bool] = []
    original = Image.Image.load

    def tracking_load(self: Image.Image, *args: object, **kwargs: object) -> object:
        decoded.append(True)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Image.Image, "load", tracking_load)
    with pytest.raises(ImageExcludedError):
        load_image("https://example.com/a.png", None, LIMITS)
    assert decoded == []  # 除外する画像は、全体をデコードしない


def test_describe_error_shows_the_reason_without_the_class_name() -> None:
    message = describe_error(ImageExcludedError("小さい画像のため除外しました(幅 50px、基準は 150px 以下)。"))
    assert message.startswith("小さい画像のため除外しました")
    assert "ImageExcludedError" not in message


# --- 設定 ---


def test_settings_defaults_are_the_legacy_values() -> None:
    settings = Settings()
    assert (settings.small_width, settings.aspect_low, settings.aspect_high) == (150, 0.277, 3.62)
    assert settings.image_limits() == LIMITS


def _ini(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "c.ini"
    path.write_text(text, encoding="utf-8")
    return path


def test_display_thresholds_can_be_changed(tmp_path: Path) -> None:
    settings = load_settings(_ini(tmp_path, "[display]\nsmall_width = 300\naspect_low = 0.5\naspect_high = 2\n"))
    assert settings.image_limits() == ImageLimits(300, 0.5, 2.0)


def test_small_width_zero_is_allowed(tmp_path: Path) -> None:
    assert load_settings(_ini(tmp_path, "[display]\nsmall_width = 0\n")).small_width == 0


@pytest.mark.parametrize("text", ["small_width = -1", "small_width = abc", "aspect_low = 0", "aspect_high = nan"])
def test_invalid_display_values_fall_back_to_defaults(tmp_path: Path, text: str) -> None:
    assert load_settings(_ini(tmp_path, f"[display]\n{text}\n")) == Settings()


def test_reversed_aspect_range_falls_back_to_defaults(tmp_path: Path) -> None:
    settings = load_settings(_ini(tmp_path, "[display]\naspect_low = 3\naspect_high = 1\nsmall_width = 200\n"))
    assert (settings.aspect_low, settings.aspect_high) == (0.277, 3.62)
    assert settings.small_width == 200  # 他の項目は残る
