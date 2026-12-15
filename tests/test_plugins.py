import logging
from pathlib import Path

from lxml import html
import pytest

from scraper import plugins


def test_load_plugins_returns_zero_when_directory_missing(tmp_path: Path) -> None:
    assert plugins.load_plugins(tmp_path / "missing") == 0


def test_load_plugins_loads_valid_files_and_skips_private_and_broken_ones(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    (tmp_path / "_ignored.py").write_text("def collect(url, tree, *, include_svg=False): return ['x.jpg']\n", encoding="utf-8")
    (tmp_path / "broken.py").write_text("def collect(:\n", encoding="utf-8")
    (tmp_path / "no_collect.py").write_text("VALUE = 1\n", encoding="utf-8")
    (tmp_path / "valid.py").write_text(
        "def collect(url, tree, *, include_svg=False):\n"
        "    if 'match' in url:\n"
        "        return ['from_plugin.jpg']\n"
        "    return None\n",
        encoding="utf-8",
    )

    with caplog.at_level(logging.WARNING, logger="scraper.plugins"):
        count = plugins.load_plugins(tmp_path)

    assert count == 1
    # 二重ロードしても重複登録されない
    assert plugins.load_plugins(tmp_path) == 0
    assert any("broken.py" in r.getMessage() for r in caplog.records)

    tree = html.fromstring("<html></html>")
    assert plugins.run_fallback_collectors("https://example.com/match", tree) == ["from_plugin.jpg"]
    assert plugins.run_fallback_collectors("https://example.com/other", tree) is None


def test_run_fallback_collectors_skips_errors_and_falls_through(caplog: pytest.LogCaptureFixture) -> None:
    def failing(url: str, tree: html.HtmlElement, *, include_svg: bool = False) -> list[str] | None:
        raise RuntimeError("boom")

    def passing(url: str, tree: html.HtmlElement, *, include_svg: bool = False) -> list[str] | None:
        return None

    def succeeding(url: str, tree: html.HtmlElement, *, include_svg: bool = False) -> list[str] | None:
        return ["ok.png"]

    plugins.register_fallback_collector(failing)
    plugins.register_fallback_collector(passing)
    plugins.register_fallback_collector(succeeding)

    with caplog.at_level(logging.WARNING, logger="scraper.plugins"):
        result = plugins.run_fallback_collectors("https://example.com/", html.fromstring("<html></html>"))

    assert result == ["ok.png"]
    assert any("失敗" in r.getMessage() for r in caplog.records)
