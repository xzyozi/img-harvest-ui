import logging
from pathlib import Path

import pytest

from app.storage import settings as settings_module
from app.storage.settings import Settings, load_settings
from scraper.http_client import HttpConfig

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


# --- [http] / [logging] ---


def test_http_and_logging_values_are_read(tmp_path: Path) -> None:
    text = (
        "[http]\n"
        "user_agent = my-agent/2.0 (+https://example.com)\n"
        "connect_timeout = 3.5\nread_timeout = 12\n"
        "max_page_mb = 5\nmax_image_mb = 50\n"
        "page_interval = 0\nsend_referer = no\n"
        "[logging]\nlevel = debug\nto_file = false\n"
    )
    loaded = load_settings(_write(tmp_path / "c.ini", text))
    assert loaded == Settings(
        user_agent="my-agent/2.0 (+https://example.com)",
        connect_timeout=3.5,
        read_timeout=12.0,
        max_page_mb=5,
        max_image_mb=50,
        page_interval_sec=0.0,
        send_referer=False,
        log_level="DEBUG",  # 大文字に正規化される
        log_to_file=False,
    )


def test_http_config_is_built_from_settings() -> None:
    config = Settings(max_page_mb=2, max_image_mb=3, page_interval_sec=2.5, send_referer=False).http_config()
    assert config.max_page_bytes == 2 * 1024 * 1024
    assert config.max_image_bytes == 3 * 1024 * 1024
    assert config.page_interval_sec == 2.5
    assert config.send_referer is False
    assert config.user_agent == Settings().user_agent


def test_settings_defaults_match_http_config_defaults() -> None:
    """INI の既定値(Settings)と、通信の既定値(HttpConfig)が食い違わないこと。"""
    assert Settings().http_config() == HttpConfig()


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("connect_timeout", "0"),
        ("connect_timeout", "-1"),
        ("connect_timeout", "abc"),
        ("connect_timeout", "nan"),
        ("read_timeout", "inf"),
        ("max_page_mb", "0"),
        ("max_page_mb", "1.5"),
        ("max_image_mb", "-3"),
        ("page_interval", "-0.5"),
        ("page_interval", "soon"),
        ("send_referer", "maybe"),
    ],
)
def test_invalid_http_values_fall_back_to_defaults(tmp_path: Path, key: str, value: str) -> None:
    assert load_settings(_write(tmp_path / "c.ini", f"[http]\n{key} = {value}\n")) == Settings()


@pytest.mark.parametrize(
    "user_agent",
    ["", "   ", "日本語のエージェント", "agent\x7f", "agent/1.0 \u00e9"],
    ids=["empty", "blank", "japanese", "control-char", "latin1"],
)
def test_invalid_user_agent_falls_back_to_default(tmp_path: Path, user_agent: str) -> None:
    loaded = load_settings(_write(tmp_path / "c.ini", f"[http]\nuser_agent = {user_agent}\n"))
    assert loaded.user_agent == Settings().user_agent


def test_ca_bundle_is_used_when_the_file_exists(tmp_path: Path) -> None:
    pem = tmp_path / "corp-root.pem"
    pem.write_text("-----BEGIN CERTIFICATE-----\n-----END CERTIFICATE-----\n", encoding="utf-8")
    loaded = load_settings(_write(tmp_path / "c.ini", f"[http]\nca_bundle = {pem}\n"))
    assert loaded.ca_bundle == str(pem)
    assert loaded.http_config().ca_bundle == str(pem)


def test_ca_bundle_defaults_to_empty_meaning_the_standard_certificates(tmp_path: Path) -> None:
    assert Settings().ca_bundle == ""
    assert load_settings(_write(tmp_path / "c.ini", "[http]\nca_bundle =\n")).ca_bundle == ""


def test_missing_ca_bundle_file_falls_back_to_default_and_warns(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """存在しないパスのまま使うと、すべての通信が失敗するため、既定の証明書に戻す。"""
    with caplog.at_level(logging.WARNING, logger="app.storage.settings"):
        loaded = load_settings(_write(tmp_path / "c.ini", f"[http]\nca_bundle = {tmp_path / 'nothing.pem'}\n"))
    assert loaded.ca_bundle == ""
    messages = [record.getMessage() for record in caplog.records]
    assert any("ca_bundle" in message and "nothing.pem" in message for message in messages)
    assert not any(str(tmp_path) in message for message in messages)  # ログには、ファイル名だけを出す(絶対パスを出さない)


def test_ca_bundle_must_be_a_file_not_a_directory(tmp_path: Path) -> None:
    assert load_settings(_write(tmp_path / "c.ini", f"[http]\nca_bundle = {tmp_path}\n")).ca_bundle == ""


def test_invalid_log_level_falls_back_to_default(tmp_path: Path) -> None:
    assert load_settings(_write(tmp_path / "c.ini", "[logging]\nlevel = verbose\n")).log_level == "INFO"


def test_one_invalid_value_does_not_discard_the_others(tmp_path: Path) -> None:
    text = "[http]\nconnect_timeout = abc\nmax_page_mb = 7\n[window]\nwidth = 1500\n"
    assert load_settings(_write(tmp_path / "c.ini", text)) == Settings(max_page_mb=7, window_width=1500)


def test_invalid_value_is_logged_as_warning(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger="app.storage.settings"):
        load_settings(_write(tmp_path / "c.ini", "[http]\nconnect_timeout = abc\n"))
    assert any("connect_timeout" in record.getMessage() for record in caplog.records)


def test_missing_keys_are_not_logged_as_warnings(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger="app.storage.settings"):
        load_settings(_write(tmp_path / "c.ini", "[window]\nwidth = 1200\n"))
        load_settings(tmp_path / "none.ini")
    assert not caplog.records


def test_syntax_error_is_logged_as_warning(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger="app.storage.settings"):
        load_settings(_write(tmp_path / "c.ini", "width = 1\n"))
    assert any("読めない" in record.getMessage() for record in caplog.records)


def test_example_file_matches_defaults(tmp_path: Path) -> None:
    """config.example.ini の値がコード上の既定値と一致し、キーが実際に読み込まれること。"""
    example = PROJECT_ROOT / "config.example.ini"
    assert load_settings(example) == Settings()

    # 既定値と同じ値では「読めたのか既定値に戻ったのか」区別できないため、値を変えて読めることを確認する
    text = example.read_text(encoding="utf-8")
    assert "width = 1000" in text
    changed = _write(tmp_path / "changed.ini", text.replace("width = 1000", "width = 1234"))
    assert load_settings(changed).window_width == 1234
