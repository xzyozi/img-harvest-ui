from pathlib import Path

import pytest

from app.storage import settings as settings_module
from app.storage.settings import Settings, load_settings

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _write(path: Path, text: str, encoding: str = "utf-8") -> Path:
    path.write_text(text, encoding=encoding)
    return path


def test_missing_file_returns_defaults(tmp_path: Path) -> None:
    assert load_settings(tmp_path / "none.ini") == Settings()


def test_valid_file_overrides_values(tmp_path: Path) -> None:
    path = _write(tmp_path / "c.ini", "[window]\nwidth = 1280\nheight = 720\n")
    assert load_settings(path) == Settings(window_width=1280, window_height=720)


def test_comments_are_allowed(tmp_path: Path) -> None:
    text = "# 先頭のコメント\n[window]\n; セミコロンのコメント\nwidth = 1280  \n# height はあえて指定しない\n"
    assert load_settings(_write(tmp_path / "c.ini", text)) == Settings(window_width=1280)


def test_partial_file_keeps_defaults_for_missing_keys(tmp_path: Path) -> None:
    assert load_settings(_write(tmp_path / "c.ini", "[window]\nwidth = 1280\n")) == Settings(window_width=1280)


def test_missing_section_keeps_defaults(tmp_path: Path) -> None:
    assert load_settings(_write(tmp_path / "c.ini", "[other]\nwidth = 1280\n")) == Settings()


def test_keys_are_case_insensitive(tmp_path: Path) -> None:
    assert load_settings(_write(tmp_path / "c.ini", "[window]\nWidth = 1280\n")) == Settings(window_width=1280)


def test_empty_file_returns_defaults(tmp_path: Path) -> None:
    assert load_settings(_write(tmp_path / "c.ini", "")) == Settings()


def test_utf8_bom_is_accepted(tmp_path: Path) -> None:
    path = _write(tmp_path / "c.ini", "[window]\nwidth = 1280\n", encoding="utf-8-sig")
    assert load_settings(path) == Settings(window_width=1280)


@pytest.mark.parametrize(
    "text",
    [
        "width = 1280\n",  # セクション見出しがない
        "[window\nwidth = 1280\n",  # 見出しが壊れている
        "[window]\nwidth = 1\nwidth = 2\n",  # キーが重複している
    ],
)
def test_syntax_error_returns_defaults(tmp_path: Path, text: str) -> None:
    assert load_settings(_write(tmp_path / "c.ini", text)) == Settings()


def test_undecodable_file_returns_defaults(tmp_path: Path) -> None:
    path = tmp_path / "c.ini"
    path.write_bytes("[window]\nwidth = 1280 # ".encode("cp932") + "あ".encode("cp932") + b"\n")
    assert load_settings(path) == Settings()


def test_invalid_values_fall_back_per_field(tmp_path: Path) -> None:
    path = _write(tmp_path / "c.ini", "[window]\nwidth = wide\nheight = 800\n")
    assert load_settings(path) == Settings(window_height=800)


@pytest.mark.parametrize("value", ["0", "-5", "1.5", "true", ""])
def test_non_positive_or_non_integer_values_are_rejected(tmp_path: Path, value: str) -> None:
    path = _write(tmp_path / "c.ini", f"[window]\nwidth = {value}\n")
    assert load_settings(path) == Settings()


def test_percent_sign_is_not_interpolated(tmp_path: Path) -> None:
    # interpolation=None のため、% を含む値でも例外にならない(整数でないので既定値へ戻る)
    assert load_settings(_write(tmp_path / "c.ini", "[window]\nwidth = 100%\n")) == Settings()


def test_default_path_is_data_config_ini() -> None:
    assert settings_module.DEFAULT_CONFIG_PATH == PROJECT_ROOT / "data" / "config.ini"


def test_example_file_matches_defaults(tmp_path: Path) -> None:
    """config.example.ini の値がコード上の既定値と一致し、キーが実際に読み込まれること。"""
    example = PROJECT_ROOT / "config.example.ini"
    assert load_settings(example) == Settings()

    # 既定値と同じ値では「読めたのか既定値に戻ったのか」区別できないため、値を変えて読めることを確認する
    text = example.read_text(encoding="utf-8")
    assert "width = 1000" in text
    changed = _write(tmp_path / "changed.ini", text.replace("width = 1000", "width = 1234"))
    assert load_settings(changed).window_width == 1234
