from pathlib import Path

from app.storage.settings import Settings, load_settings


def _write(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


def test_missing_file_returns_defaults(tmp_path: Path) -> None:
    assert load_settings(tmp_path / "none.json") == Settings()


def test_valid_file_overrides_values(tmp_path: Path) -> None:
    path = _write(tmp_path / "c.json", '{"window_width": 1280, "window_height": 720}')
    assert load_settings(path) == Settings(window_width=1280, window_height=720)


def test_partial_file_keeps_defaults_for_missing_keys(tmp_path: Path) -> None:
    path = _write(tmp_path / "c.json", '{"window_width": 1280}')
    assert load_settings(path) == Settings(window_width=1280)


def test_invalid_json_returns_defaults(tmp_path: Path) -> None:
    assert load_settings(_write(tmp_path / "c.json", "{not json")) == Settings()


def test_non_object_json_returns_defaults(tmp_path: Path) -> None:
    assert load_settings(_write(tmp_path / "c.json", "[1, 2]")) == Settings()


def test_invalid_values_fall_back_per_field(tmp_path: Path) -> None:
    path = _write(tmp_path / "c.json", '{"window_width": "wide", "window_height": 800}')
    assert load_settings(path) == Settings(window_height=800)


def test_non_positive_and_bool_values_are_rejected(tmp_path: Path) -> None:
    path = _write(tmp_path / "c.json", '{"window_width": 0, "window_height": true}')
    assert load_settings(path) == Settings()
