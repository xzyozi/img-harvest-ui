"""外部ブラウザで URL を開く(実際にブラウザは起動しない)と、その設定。"""

from pathlib import Path
import subprocess
import webbrowser

import pytest

from app.services import browser
from app.services.browser import is_openable, open_url
from app.storage.settings import Settings, load_settings

URL = "https://example.com/a.jpg"


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> dict[str, list[object]]:
    """ブラウザの起動を記録に差し替える。既定は成功する。"""
    recorded: dict[str, list[object]] = {"default": [], "custom": []}

    def fake_default(url: str) -> bool:
        recorded["default"].append(url)
        return True

    def fake_custom(path: str, url: str) -> bool:
        recorded["custom"].append((path, url))
        return True

    monkeypatch.setattr(browser, "_open_default", fake_default)
    monkeypatch.setattr(browser, "_open_with", fake_custom)
    return recorded


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://example.com/a.jpg", True),
        ("http://example.com/", True),
        ("  https://example.com/a.jpg  ", True),
        ("file:///C:/Windows/system32/calc.exe", False),
        ("javascript:alert(1)", False),
        ("data:image/png;base64,AAAA", False),
        ("ftp://example.com/a.jpg", False),
        ("https://", False),
        ("", False),
        ("example.com/a.jpg", False),
    ],
)
def test_only_http_urls_are_openable(url: str, expected: bool) -> None:
    assert is_openable(url) is expected


def test_default_browser_is_used_without_a_path(calls: dict[str, list[object]]) -> None:
    assert open_url(URL)
    assert calls == {"default": [URL], "custom": []}


def test_url_is_stripped_before_opening(calls: dict[str, list[object]]) -> None:
    assert open_url(f"  {URL}\n")
    assert calls["default"] == [URL]


@pytest.mark.parametrize("url", ["file:///C:/a.exe", "javascript:alert(1)", "data:text/html,x", ""])
def test_non_http_urls_are_never_passed_to_a_browser(calls: dict[str, list[object]], url: str, tmp_path: Path) -> None:
    exe = tmp_path / "browser.exe"
    exe.write_text("x")
    assert not open_url(url, str(exe))
    assert calls == {"default": [], "custom": []}


def test_configured_browser_is_used_when_it_exists(calls: dict[str, list[object]], tmp_path: Path) -> None:
    exe = tmp_path / "browser.exe"
    exe.write_text("x")
    assert open_url(URL, str(exe))
    assert calls == {"default": [], "custom": [(str(exe), URL)]}


def test_missing_browser_path_falls_back_to_the_default(calls: dict[str, list[object]], tmp_path: Path) -> None:
    assert open_url(URL, str(tmp_path / "nothing.exe"))
    assert calls == {"default": [URL], "custom": []}


def test_directory_as_browser_path_falls_back_to_the_default(calls: dict[str, list[object]], tmp_path: Path) -> None:
    assert open_url(URL, str(tmp_path))
    assert calls["default"] == [URL]


def test_configured_browser_that_fails_to_start_falls_back(
    monkeypatch: pytest.MonkeyPatch, calls: dict[str, list[object]], tmp_path: Path
) -> None:
    exe = tmp_path / "browser.exe"
    exe.write_text("x")

    def broken(path: str, url: str) -> bool:
        raise OSError("cannot start")

    monkeypatch.setattr(browser, "_open_with", broken)
    assert open_url(URL, str(exe))
    assert calls["default"] == [URL]


def test_configured_browser_that_reports_failure_falls_back(
    monkeypatch: pytest.MonkeyPatch, calls: dict[str, list[object]], tmp_path: Path
) -> None:
    exe = tmp_path / "browser.exe"
    exe.write_text("x")
    monkeypatch.setattr(browser, "_open_with", lambda path, url: False)
    assert open_url(URL, str(exe))
    assert calls["default"] == [URL]


def test_returns_false_when_nothing_can_open(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(browser, "_open_default", lambda url: False)
    assert not open_url(URL)


def test_returns_false_when_no_browser_is_available(monkeypatch: pytest.MonkeyPatch) -> None:
    def no_browser(url: str) -> bool:
        raise webbrowser.Error("could not locate runnable browser")

    monkeypatch.setattr(browser, "_open_default", no_browser)
    assert not open_url(URL)


def test_custom_browser_runs_the_executable_without_a_shell(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    started: list[list[str]] = []

    class FakePopen:
        def __init__(self, args: list[str], **kwargs: object) -> None:
            started.append(args)

        def poll(self) -> None:
            return None

    monkeypatch.setattr(subprocess, "Popen", FakePopen)
    url = "https://example.com/a.jpg?x=1&y=2;calc"
    assert browser._open_with(str(tmp_path / "chrome.exe"), url)
    assert started == [[str(tmp_path / "chrome.exe"), url]]  # URL は1つの引数として渡る


# --- 設定 ---


def test_browser_path_defaults_to_empty() -> None:
    assert Settings().browser_path == ""


def _ini(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "c.ini"
    path.write_text(text, encoding="utf-8")
    return path


def test_browser_path_is_read_from_the_ini(tmp_path: Path) -> None:
    ini = _ini(tmp_path, "[browser]\npath = C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe\n")
    assert load_settings(ini).browser_path == r"C:\Program Files\Google\Chrome\Application\chrome.exe"


def test_quotes_around_the_path_are_removed(tmp_path: Path) -> None:
    ini = _ini(tmp_path, '[browser]\npath = "C:\\Program Files\\x\\browser.exe"\n')
    assert load_settings(ini).browser_path == r"C:\Program Files\x\browser.exe"


def test_empty_browser_path_means_default_browser(tmp_path: Path) -> None:
    assert load_settings(_ini(tmp_path, "[browser]\npath =\n")).browser_path == ""


def test_browser_path_with_control_characters_is_rejected(tmp_path: Path) -> None:
    ini = _ini(tmp_path, "[browser]\npath = a\x07b\n")
    assert load_settings(ini).browser_path == ""
