from collections.abc import Iterator
import io
import json
import logging
from pathlib import Path

from lxml import html
from PIL import Image
import pytest
import requests

from app import cli
from app.logging_setup import _HANDLER_TAG
from conftest import FakeResponse

URL = "https://example.com/gallery/"
IMAGES = ["https://example.com/a.jpg", "https://example.com/b.png", "https://example.com/c.gif"]


@pytest.fixture(autouse=True)
def _cli_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[None]:
    """実際の data/ にログを書かない。ルートロガーの設定は、テスト後に元へ戻す。"""
    monkeypatch.setattr(cli, "DEFAULT_LOG_DIR", tmp_path / "logs")
    root = logging.getLogger()
    level = root.level
    yield
    for handler in [h for h in root.handlers if getattr(h, _HANDLER_TAG, False)]:
        root.removeHandler(handler)
        handler.close()
    root.setLevel(level)


def _run(*argv: str) -> int:
    return cli.main(["--config", "no-such-file.ini", *argv])


def _fake_collect(monkeypatch: pytest.MonkeyPatch, result: list[str] | Exception) -> list[list[str]]:
    """収集関数をフェイクにし、渡された URL を記録して返す。"""
    calls: list[list[str]] = []

    def single(url: str) -> list[str]:
        calls.append([url])
        if isinstance(result, Exception):
            raise result
        return result

    def multi(urls: list[str]) -> list[str]:
        calls.append(list(urls))
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(cli, "SurDeep_imgthread", single)
    monkeypatch.setattr(cli, "img_webS_srcList", multi)
    return calls


# --- collect ---


def test_collect_single_url_prints_count_and_numbered_urls(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    calls = _fake_collect(monkeypatch, IMAGES)
    assert _run("collect", URL) == cli.EXIT_OK

    out = capsys.readouterr().out
    assert "収集: 3 件" in out
    assert "   1  https://example.com/a.jpg" in out
    assert "   3  https://example.com/c.gif" in out
    assert calls == [[URL]]


def test_collect_multiple_urls_uses_the_multi_page_collector(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _fake_collect(monkeypatch, IMAGES)
    assert _run("collect", URL, "https://example.com/second/") == cli.EXIT_OK
    assert calls == [[URL, "https://example.com/second/"]]


def test_collect_json_output(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _fake_collect(monkeypatch, IMAGES)
    assert _run("--json", "collect", URL) == cli.EXIT_OK
    payload = json.loads(capsys.readouterr().out)
    assert payload == {"sources": [URL], "count": 3, "urls": IMAGES, "verify": []}


@pytest.mark.parametrize(
    "argv",
    [
        ("--json", "collect", URL),  # サブコマンドの前
        ("collect", URL, "--json"),  # サブコマンドの後ろ(URL の後)
        ("collect", "--json", URL),  # サブコマンドの直後
    ],
)
def test_common_options_are_accepted_before_and_after_the_subcommand(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], argv: tuple[str, ...]
) -> None:
    _fake_collect(monkeypatch, IMAGES)
    assert _run(*argv) == cli.EXIT_OK
    assert json.loads(capsys.readouterr().out)["count"] == 3


def test_common_options_are_accepted_after_inspect_too(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _fake_inspect(monkeypatch)
    assert _run("inspect", URL, "--json") == cli.EXIT_OK
    assert json.loads(capsys.readouterr().out)["collected"] == 2


def test_verbose_after_the_subcommand_sets_debug_level(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_collect(monkeypatch, IMAGES)
    _run("collect", URL, "-v")
    assert logging.getLogger().level == logging.DEBUG


def test_option_given_before_the_subcommand_is_not_overridden_by_defaults(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """メイン側で指定した値を、サブコマンド側の既定値が上書きしない。"""
    _fake_collect(monkeypatch, IMAGES)
    cli.main(["--json", "-v", "--config", "no-such-file.ini", "collect", URL])
    assert json.loads(capsys.readouterr().out)["count"] == 3
    assert logging.getLogger().level == logging.DEBUG


def test_options_default_when_not_given(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _fake_collect(monkeypatch, IMAGES)
    cli.main(["collect", URL])  # --config も --json も -v も指定しない
    assert "収集: 3 件" in capsys.readouterr().out  # テキスト出力
    assert logging.getLogger().level != logging.DEBUG


def test_collect_limit_shows_first_n_but_reports_total(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _fake_collect(monkeypatch, IMAGES)
    assert _run("collect", URL, "--limit", "2") == cli.EXIT_OK
    out = capsys.readouterr().out
    assert "収集: 3 件" in out
    assert "c.gif" not in out
    assert "他 1 件" in out


def test_collect_limit_zero_shows_no_urls(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _fake_collect(monkeypatch, IMAGES)
    assert _run("--json", "collect", URL, "--limit", "0") == cli.EXIT_OK
    payload = json.loads(capsys.readouterr().out)
    assert payload["count"] == 3
    assert payload["urls"] == []


def test_collect_zero_images_returns_exit_code_3(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _fake_collect(monkeypatch, [])
    assert _run("collect", URL) == cli.EXIT_NO_IMAGES
    assert "収集: 0 件" in capsys.readouterr().out


def _http_error(status: int) -> requests.HTTPError:
    response = requests.Response()
    response.status_code = status
    return requests.HTTPError(response=response)


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (_http_error(404), "HTTP 404"),
        (requests.Timeout(), "タイムアウト"),
        (requests.ConnectionError(), "接続できません"),
    ],
)
def test_collect_failure_returns_exit_code_1_with_readable_message(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], error: Exception, expected: str
) -> None:
    _fake_collect(monkeypatch, error)
    assert _run("collect", URL) == cli.EXIT_FAILED
    captured = capsys.readouterr()
    assert expected in captured.err
    assert captured.out == ""  # 失敗時は、結果を標準出力に出さない


@pytest.mark.parametrize("bad", ["not-a-url", "ftp://example.com/", "example.com", "file:///etc/passwd", ""])
def test_collect_rejects_invalid_urls_without_fetching(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], bad: str
) -> None:
    calls = _fake_collect(monkeypatch, IMAGES)
    assert _run("collect", URL, bad) == cli.EXIT_USAGE
    assert "http" in capsys.readouterr().err
    assert calls == []  # 1つでも不正なら、1件も取得しない


@pytest.mark.parametrize("option", ["--limit", "--verify"])
def test_collect_rejects_negative_numbers(monkeypatch: pytest.MonkeyPatch, option: str) -> None:
    calls = _fake_collect(monkeypatch, IMAGES)
    assert _run("collect", URL, option, "-1") == cli.EXIT_USAGE
    assert calls == []


def test_missing_command_and_missing_url_are_usage_errors(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as no_command:
        _run()
    assert no_command.value.code == cli.EXIT_USAGE
    with pytest.raises(SystemExit) as no_url:
        _run("collect")
    assert no_url.value.code == cli.EXIT_USAGE
    assert capsys.readouterr().err  # 使い方が表示される


# --- collect --verify ---


def _verify_loader(monkeypatch: pytest.MonkeyPatch, failing: set[str]) -> list[tuple[str, str | None]]:
    calls: list[tuple[str, str | None]] = []

    def fake_load(url: str, referer: str | None = None) -> Image.Image:
        calls.append((url, referer))
        if url in failing:
            raise _http_error(403)
        image = Image.new("RGB", (40, 30))
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        return Image.open(io.BytesIO(buffer.getvalue()))

    monkeypatch.setattr(cli, "load_image", fake_load)
    return calls


def test_verify_loads_only_the_first_n_with_the_source_page_as_referer(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _fake_collect(monkeypatch, IMAGES)
    loads = _verify_loader(monkeypatch, failing=set())
    assert _run("collect", URL, "--verify", "2") == cli.EXIT_OK

    assert loads == [(IMAGES[0], URL), (IMAGES[1], URL)]  # 先頭2枚だけ。Referer は収集元のページ
    out = capsys.readouterr().out
    assert "検証: 先頭 2 枚を取得" in out
    assert "OK    40x30 PNG" in out


def test_verify_failure_returns_exit_code_4_and_shows_reason(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _fake_collect(monkeypatch, IMAGES)
    _verify_loader(monkeypatch, failing={IMAGES[1]})
    assert _run("collect", URL, "--verify", "3") == cli.EXIT_VERIFY_FAILED

    out = capsys.readouterr().out
    assert "FAIL  HTTPError" in out
    assert "HTTP 403" in out
    assert out.count("OK ") == 2  # 失敗があっても、残りの画像は確認する


def test_verify_results_are_in_json(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _fake_collect(monkeypatch, IMAGES)
    _verify_loader(monkeypatch, failing={IMAGES[1]})
    _run("--json", "collect", URL, "--verify", "2")
    verify = json.loads(capsys.readouterr().out)["verify"]
    assert verify[0] == {"url": IMAGES[0], "ok": True, "width": 40, "height": 30, "format": "PNG"}
    assert verify[1]["ok"] is False
    assert verify[1]["error"] == "HTTPError"


def test_verify_more_than_available_checks_only_what_exists(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_collect(monkeypatch, IMAGES[:1])
    loads = _verify_loader(monkeypatch, failing=set())
    assert _run("collect", URL, "--verify", "10") == cli.EXIT_OK
    assert len(loads) == 1


def test_verify_is_skipped_when_nothing_was_collected(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_collect(monkeypatch, [])
    loads = _verify_loader(monkeypatch, failing=set())
    assert _run("collect", URL, "--verify", "3") == cli.EXIT_NO_IMAGES
    assert loads == []


# --- inspect ---

INSPECT_HTML = """
<html><body>
  <img src="a.jpg">
  <img src="b.jpg" data-original="c.jpg" srcset="d-1x.jpg 1x, d-2x.jpg 2x">
</body></html>
"""


def _fake_inspect(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "fetch_tree", lambda url: html.fromstring(INSPECT_HTML.encode(), base_url=url))
    # 収集できているのは、img[src] の2件だけ
    monkeypatch.setattr(cli, "SurDeep_imgthread", lambda url: [f"{URL}a.jpg", f"{URL}b.jpg"])


def test_inspect_shows_missed_images_per_way_of_writing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _fake_inspect(monkeypatch)
    assert _run("inspect", URL) == cli.EXIT_OK

    out = capsys.readouterr().out
    rows = {line.split()[0]: line.split()[-3:] for line in out.splitlines() if line.startswith(("img[", "source["))}
    assert rows["img[src]"] == ["2", "2", "0"]  # 見つかった・収集済み・未収集
    assert rows["img[data-original]"] == ["1", "0", "1"]
    assert rows["img[srcset]"] == ["2", "0", "2"]
    assert f"{URL}c.jpg" in out  # 未収集の例
    assert f"{URL}d-2x.jpg" in out


def test_inspect_json_output(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _fake_inspect(monkeypatch)
    assert _run("--json", "inspect", URL) == cli.EXIT_OK
    payload = json.loads(capsys.readouterr().out)
    by_name = {row["name"]: row for row in payload["sources"]}
    assert payload["collected"] == 2
    assert by_name["img[data-original]"] == {
        "name": "img[data-original]",
        "found": 1,
        "collected": 0,
        "missed": [f"{URL}c.jpg"],
    }


def test_inspect_invalid_url_is_a_usage_error(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_inspect(monkeypatch)
    assert _run("inspect", "not-a-url") == cli.EXIT_USAGE


def test_inspect_failure_returns_exit_code_1(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    def failing(url: str) -> html.HtmlElement:
        raise requests.Timeout()

    monkeypatch.setattr(cli, "fetch_tree", failing)
    assert _run("inspect", URL) == cli.EXIT_FAILED
    assert "タイムアウト" in capsys.readouterr().err


# --- 共通 ---


def test_verbose_sets_debug_level(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_collect(monkeypatch, IMAGES)
    _run("-v", "collect", URL)
    assert logging.getLogger().level == logging.DEBUG


def test_default_level_comes_from_settings(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _fake_collect(monkeypatch, IMAGES)
    config = tmp_path / "c.ini"
    config.write_text("[logging]\nlevel = WARNING\nto_file = false\n", encoding="utf-8")
    cli.main(["--config", str(config), "collect", URL])
    assert logging.getLogger().level == logging.WARNING


def test_settings_are_applied_to_http(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from scraper import http_client

    _fake_collect(monkeypatch, IMAGES)
    config = tmp_path / "c.ini"
    config.write_text("[http]\nmax_page_mb = 3\nuser_agent = custom-agent/9\n[logging]\nto_file = false\n", encoding="utf-8")
    cli.main(["--config", str(config), "collect", URL])
    assert http_client.get_config().max_page_bytes == 3 * 1024 * 1024
    assert http_client.get_config().user_agent == "custom-agent/9"


def test_output_is_utf8_when_stdout_is_not_a_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    """パイプやリダイレクトでは、実行環境の文字コード(日本語 Windows では cp932)ではなく UTF-8 で出す。"""
    raw = io.BytesIO()
    stream = io.TextIOWrapper(raw, encoding="cp932")
    monkeypatch.setattr("sys.stdout", stream)
    monkeypatch.setattr("sys.stderr", io.TextIOWrapper(io.BytesIO(), encoding="cp932"))
    _fake_collect(monkeypatch, IMAGES)

    _run("collect", URL)
    stream.flush()
    assert "収集: 3 件" in raw.getvalue().decode("utf-8")


def test_real_collection_path_works_end_to_end_with_fake_http(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """収集関数をフェイクにせず、通信(_get)だけをフェイクにして、CLI から収集までを通す。"""
    from scraper import http_client

    page = '<html><body><img src="x.jpg"><img data-original="y.jpg"></body></html>'
    monkeypatch.setattr(http_client, "_get", lambda url, headers=None: FakeResponse(content=page, url=url))
    assert _run("--json", "collect", URL) == cli.EXIT_OK
    assert json.loads(capsys.readouterr().out)["urls"] == [f"{URL}x.jpg"]  # data-original は未対応(#21)
