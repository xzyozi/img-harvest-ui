"""配色(ダーク / ライト)の定義と、設定での指定。"""

from pathlib import Path
import re

import pytest

from app.storage.settings import DEFAULT_THEME, THEME_NAMES, Settings, load_settings
from app.ui.theme import DARK, LIGHT, THEMES, Theme, menu_options

HEX = re.compile(r"^#[0-9a-f]{6}$")


def _luminance(color: str) -> float:
    """WCAG の相対輝度。"""
    channels = [int(color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(foreground: str, background: str) -> float:
    lighter, darker = sorted((_luminance(foreground), _luminance(background)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


def test_theme_names_match_the_settings() -> None:
    assert tuple(THEMES) == THEME_NAMES
    assert DEFAULT_THEME in THEMES


def test_dark_is_the_default_like_the_legacy_viewer() -> None:
    assert Settings().theme == "dark"


@pytest.mark.parametrize("theme", [DARK, LIGHT], ids=lambda theme: theme.name)
def test_every_color_is_a_hex_value(theme: Theme) -> None:
    colors = [value for key, value in vars(theme).items() if key not in ("name", "label")]
    assert all(HEX.match(color) for color in colors), colors


@pytest.mark.parametrize("theme", [DARK, LIGHT], ids=lambda theme: theme.name)
@pytest.mark.parametrize(
    ("foreground", "background", "minimum"),
    [
        ("fg", "bg", 4.5),  # 通常の文字
        ("fg", "field_bg", 4.5),  # 入力欄の文字
        ("fg", "button_bg", 4.5),
        ("fg", "button_active", 4.5),  # ボタンの上にマウスがあるとき
        ("canvas_fg", "canvas_bg", 4.5),  # 画像の領域のメッセージ
        ("select_fg", "select_bg", 4.5),  # 選択範囲、メニューの選択項目
        ("disabled_fg", "bg", 3.0),  # 無効な項目は、読めることだけを求める
    ],
)
def test_text_is_readable_in_every_theme(theme: Theme, foreground: str, background: str, minimum: float) -> None:
    ratio = contrast(getattr(theme, foreground), getattr(theme, background))
    assert ratio >= minimum, f"{theme.name}: {foreground} on {background} = {ratio:.2f}"


def test_dark_and_light_differ_clearly() -> None:
    assert _luminance(DARK.bg) < 0.1
    assert _luminance(LIGHT.bg) > 0.7


def test_menu_options_use_the_theme_colors() -> None:
    options = menu_options(DARK)
    assert options["background"] == DARK.field_bg
    assert options["foreground"] == DARK.fg
    assert options["activebackground"] == DARK.select_bg


# --- 設定(INI) ---


def _ini(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "c.ini"
    path.write_text(text, encoding="utf-8")
    return path


@pytest.mark.parametrize(("value", "expected"), [("light", "light"), ("Light", "light"), ("DARK", "dark"), (" dark ", "dark")])
def test_theme_is_read_from_the_ini(tmp_path: Path, value: str, expected: str) -> None:
    assert load_settings(_ini(tmp_path, f"[window]\ntheme = {value}\n")).theme == expected


@pytest.mark.parametrize("value", ["blue", "", "DarkTeal6"])
def test_invalid_theme_falls_back_to_the_default(tmp_path: Path, value: str) -> None:
    assert load_settings(_ini(tmp_path, f"[window]\ntheme = {value}\n")).theme == DEFAULT_THEME


def test_theme_does_not_disturb_the_window_size(tmp_path: Path) -> None:
    settings = load_settings(_ini(tmp_path, "[window]\nwidth = 1280\ntheme = light\n"))
    assert (settings.window_width, settings.theme) == (1280, "light")
